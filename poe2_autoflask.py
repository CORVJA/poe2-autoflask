"""
PoE 2 Flask Monitor — protótipo de leitura visual + acionamento de teclas.
Use por sua conta e risco: automação pode contrariar regras do jogo e resultar
em sanções. Não lê memória, não injeta código e não altera arquivos do jogo.

Instalação:
    py -m pip install -r requirements.txt
Execução:
    py poe2_autoflask.py
"""

import threading
import time
import json
import sys
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox
from dataclasses import dataclass

import cv2
import mss
import numpy as np
import pyautogui
from PIL import Image, ImageTk

pyautogui.FAILSAFE = True
pyautogui.PAUSE = 0.02


@dataclass
class Region:
    left: int
    top: int
    width: int
    height: int


class ScreenSelector:
    """Permite selecionar uma região da tela arrastando o mouse."""
    def __init__(self, parent, title, callback):
        self.parent = parent
        self.callback = callback
        self.win = tk.Toplevel(parent)
        self.win.title(title)
        self.win.attributes("-topmost", True)
        self.win.attributes("-fullscreen", True)
        self.win.attributes("-alpha", 0.35)
        self.win.configure(bg="black")
        self.canvas = tk.Canvas(self.win, cursor="cross", bg="black",
                                highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        with mss.mss() as sct:
            mon = sct.monitors[1]
            shot = np.array(sct.grab(mon))
            shot = cv2.cvtColor(shot, cv2.COLOR_BGRA2RGB)
        self.photo = ImageTk.PhotoImage(Image.fromarray(shot))
        self.canvas.create_image(0, 0, image=self.photo, anchor="nw")
        self.start = None
        self.rect = None
        self.canvas.bind("<ButtonPress-1>", self.down)
        self.canvas.bind("<B1-Motion>", self.move)
        self.canvas.bind("<ButtonRelease-1>", self.up)
        self.win.bind("<Escape>", lambda e: self.win.destroy())
        tk.Label(self.win, text="Arraste para marcar somente a parte colorida do ORBE. ESC cancela.",
                 bg="#111827", fg="white", font=("Segoe UI", 13, "bold"),
                 padx=16, pady=10).place(x=20, y=20)

    def down(self, event):
        self.start = (event.x, event.y)
        if self.rect:
            self.canvas.delete(self.rect)
        self.rect = self.canvas.create_rectangle(event.x, event.y, event.x, event.y,
                                                 outline="#facc15", width=3)

    def move(self, event):
        if self.start and self.rect:
            self.canvas.coords(self.rect, self.start[0], self.start[1], event.x, event.y)

    def up(self, event):
        if not self.start:
            return
        x1, y1 = self.start
        x2, y2 = event.x, event.y
        left, top = min(x1, x2), min(y1, y2)
        width, height = abs(x2-x1), abs(y2-y1)
        if width < 20 or height < 20:
            messagebox.showwarning("Região pequena", "Selecione uma área maior.")
            return
        self.win.destroy()
        self.callback(Region(int(left), int(top), int(width), int(height)))


class AutoFlaskApp:
    def __init__(self, root):
        self.root = root
        self.root.title("PoE 2 • Flask Monitor")
        self.root.geometry("650x650")
        self.root.minsize(610, 610)
        self.root.configure(bg="#0b1020")
        self.life_region = None
        self.mana_region = None
        self.running = False
        self.worker = None
        self.last_life_trigger = False
        self.last_mana_trigger = False
        self.last_life = None
        self.last_mana = None
        self.lock = threading.Lock()

        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TCombobox", fieldbackground="#1f2937", background="#1f2937",
                        foreground="white")
        self.build_ui()
        base_dir = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).parent
        self.config_path = base_dir / "poe2_autoflask_config.json"
        self.load_config()
        for variable in (self.life_threshold, self.mana_threshold, self.life_key,
                         self.mana_key, self.interval, self.hysteresis):
            variable.trace_add("write", self.schedule_save)
        self.root.protocol("WM_DELETE_WINDOW", self.close)

    def build_ui(self):
        header = tk.Frame(self.root, bg="#111a2e", padx=22, pady=18)
        header.pack(fill="x")
        tk.Label(header, text="POE 2  /  FLASK MONITOR", bg="#111a2e",
                 fg="#f8fafc", font=("Segoe UI", 18, "bold")).pack(anchor="w")
        tk.Label(header, text="Leitura visual dos orbes • calibração manual",
                 bg="#111a2e", fg="#94a3b8", font=("Segoe UI", 10)).pack(anchor="w", pady=(4,0))

        warning = tk.Label(self.root,
            text="ATENÇÃO: automação pode violar regras do jogo. Use por sua conta e risco.",
            bg="#3b1d25", fg="#fecaca", font=("Segoe UI", 9, "bold"), padx=10, pady=9)
        warning.pack(fill="x", padx=18, pady=(14, 8))

        cards = tk.Frame(self.root, bg="#0b1020")
        cards.pack(fill="x", padx=18, pady=8)
        self.life_card = self.make_card(cards, "VIDA", "#ef4444", 0)
        self.mana_card = self.make_card(cards, "MANA", "#3b82f6", 1)

        config = tk.Frame(self.root, bg="#111a2e", padx=18, pady=16)
        config.pack(fill="x", padx=18, pady=10)
        tk.Label(config, text="CONFIGURAÇÃO", bg="#111a2e", fg="#e2e8f0",
                 font=("Segoe UI", 11, "bold")).grid(row=0, column=0, columnspan=4, sticky="w", pady=(0,12))

        self.life_threshold = tk.IntVar(value=50)
        self.mana_threshold = tk.IntVar(value=30)
        self.life_key = tk.StringVar(value="1")
        self.mana_key = tk.StringVar(value="2")
        self.interval = tk.DoubleVar(value=0.12)
        self.hysteresis = tk.IntVar(value=8)

        self.add_setting(config, "Ativar vida abaixo de (%)", self.life_threshold, 1, 1)
        self.add_setting(config, "Tecla do frasco de vida", self.life_key, 1, 3, entry=True)
        self.add_setting(config, "Ativar mana abaixo de (%)", self.mana_threshold, 2, 1)
        self.add_setting(config, "Tecla do frasco de mana", self.mana_key, 2, 3, entry=True)
        self.add_setting(config, "Rearme após recuperar (%)", self.hysteresis, 3, 1)
        self.add_setting(config, "Intervalo de leitura (seg.)", self.interval, 3, 3)

        calib = tk.Frame(self.root, bg="#0b1020")
        calib.pack(fill="x", padx=18, pady=6)
        self.life_region_label = tk.Label(calib, text="Vida: não calibrada", bg="#0b1020", fg="#fca5a5")
        self.life_region_label.grid(row=0, column=0, sticky="w", pady=4)
        tk.Button(calib, text="Selecionar região da vida", command=lambda: self.select_region("life"),
                  bg="#7f1d1d", fg="white", relief="flat", padx=12, pady=8).grid(row=0, column=1, padx=6)
        self.mana_region_label = tk.Label(calib, text="Mana: não calibrada", bg="#0b1020", fg="#93c5fd")
        self.mana_region_label.grid(row=1, column=0, sticky="w", pady=4)
        tk.Button(calib, text="Selecionar região da mana", command=lambda: self.select_region("mana"),
                  bg="#1e40af", fg="white", relief="flat", padx=12, pady=8).grid(row=1, column=1, padx=6)

        buttons = tk.Frame(self.root, bg="#0b1020")
        buttons.pack(fill="x", padx=18, pady=14)
        self.start_btn = tk.Button(buttons, text="▶  INICIAR", command=self.start,
                                   bg="#15803d", fg="white", font=("Segoe UI", 11, "bold"),
                                   relief="flat", padx=24, pady=12)
        self.start_btn.pack(side="left")
        self.stop_btn = tk.Button(buttons, text="■  PARAR", command=self.stop,
                                  bg="#991b1b", fg="white", font=("Segoe UI", 11, "bold"),
                                  relief="flat", padx=24, pady=12, state="disabled")
        self.stop_btn.pack(side="left", padx=10)
        self.status = tk.Label(self.root, text="Status: aguardando calibração", bg="#0b1020",
                               fg="#94a3b8", font=("Segoe UI", 10))
        self.status.pack(anchor="w", padx=22, pady=(0,10))
        tk.Button(buttons, text="↺  PADRÃO", command=self.reset_defaults,
                  bg="#334155", fg="white", font=("Segoe UI", 10, "bold"),
                  relief="flat", padx=18, pady=12).pack(side="left", padx=2)
        tk.Label(self.root, text="Dica: marque a área interna colorida do orbe, evitando a moldura.",
                 bg="#0b1020", fg="#64748b", font=("Segoe UI", 9)).pack(anchor="w", padx=22)

    def make_card(self, parent, title, color, col):
        card = tk.Frame(parent, bg="#111a2e", padx=16, pady=14)
        card.grid(row=0, column=col, sticky="nsew", padx=(0,8) if col == 0 else (8,0))
        parent.grid_columnconfigure(col, weight=1)
        tk.Label(card, text=title, bg="#111a2e", fg=color,
                 font=("Segoe UI", 10, "bold")).pack(anchor="w")
        value = tk.Label(card, text="--%", bg="#111a2e", fg="white",
                         font=("Segoe UI", 28, "bold"))
        value.pack(anchor="w", pady=5)
        detail = tk.Label(card, text="Aguardando leitura", bg="#111a2e", fg="#94a3b8")
        detail.pack(anchor="w")
        return (value, detail)

    def add_setting(self, parent, label, var, row, col, entry=False):
        tk.Label(parent, text=label, bg="#111a2e", fg="#cbd5e1",
                 font=("Segoe UI", 9)).grid(row=row, column=col-1, sticky="w", pady=5, padx=(0,8))
        if entry:
            widget = tk.Entry(parent, textvariable=var, width=9, bg="#1f2937", fg="white",
                              insertbackground="white", relief="flat")
        else:
            widget = tk.Spinbox(parent, textvariable=var, from_=0, to=100, width=8,
                                bg="#1f2937", fg="white", buttonbackground="#334155",
                                relief="flat")
        widget.grid(row=row, column=col, sticky="w", pady=5, padx=(0,18))

    def select_region(self, kind):
        self.root.withdraw()
        def done(region):
            if kind == "life":
                self.life_region = region
                self.life_region_label.config(text=f"Vida: {region.width}×{region.height} em ({region.left},{region.top})")
            else:
                self.mana_region = region
                self.mana_region_label.config(text=f"Mana: {region.width}×{region.height} em ({region.left},{region.top})")
            self.save_config()
            self.root.deiconify()
        def cancel_restore():
            self.root.deiconify()
        # selector captures the desktop; restore main window after selection/cancel
        selector = ScreenSelector(self.root, f"Calibrar {kind}", done)
        selector.win.bind("<Destroy>", lambda e: cancel_restore() if e.widget == selector.win else None)


    def schedule_save(self, *_):
        # Salva após pequenas alterações nos campos, sem gravar a cada tecla.
        if hasattr(self, "_save_job"):
            try:
                self.root.after_cancel(self._save_job)
            except Exception:
                pass
        self._save_job = self.root.after(500, self.save_config)

    def save_config(self):
        if not hasattr(self, "config_path"):
            return
        data = {
            "life_threshold": self.life_threshold.get(),
            "mana_threshold": self.mana_threshold.get(),
            "life_key": self.life_key.get(),
            "mana_key": self.mana_key.get(),
            "interval": self.interval.get(),
            "hysteresis": self.hysteresis.get(),
            "life_region": vars(self.life_region) if self.life_region else None,
            "mana_region": vars(self.mana_region) if self.mana_region else None,
        }
        try:
            self.config_path.write_text(json.dumps(data, indent=2, ensure_ascii=False),
                                        encoding="utf-8")
        except Exception as exc:
            self.status.config(text=f"Não foi possível salvar configurações: {exc}", fg="#fca5a5")

    def load_config(self):
        if not self.config_path.exists():
            return
        try:
            data = json.loads(self.config_path.read_text(encoding="utf-8"))
            self.life_threshold.set(int(data.get("life_threshold", 50)))
            self.mana_threshold.set(int(data.get("mana_threshold", 30)))
            self.life_key.set(str(data.get("life_key", "1")))
            self.mana_key.set(str(data.get("mana_key", "2")))
            self.interval.set(float(data.get("interval", 0.12)))
            self.hysteresis.set(int(data.get("hysteresis", 8)))

            life = data.get("life_region")
            mana = data.get("mana_region")
            if life:
                self.life_region = Region(**life)
                r = self.life_region
                self.life_region_label.config(
                    text=f"Vida: {r.width}×{r.height} em ({r.left},{r.top})")
            if mana:
                self.mana_region = Region(**mana)
                r = self.mana_region
                self.mana_region_label.config(
                    text=f"Mana: {r.width}×{r.height} em ({r.left},{r.top})")
            self.status.config(text="Configurações anteriores carregadas", fg="#86efac")
        except Exception as exc:
            messagebox.showwarning(
                "Configuração não carregada",
                f"O arquivo de configurações está inválido ou foi alterado.\\n{exc}")

    def reset_defaults(self):
        if self.running:
            messagebox.showinfo("Monitoramento ativo", "Pare o monitoramento antes de restaurar os padrões.")
            return
        if not messagebox.askyesno("Restaurar padrões",
                                   "Apagar as regiões salvas e restaurar todas as opções padrão?"):
            return
        self.life_region = None
        self.mana_region = None
        self.life_threshold.set(50)
        self.mana_threshold.set(30)
        self.life_key.set("1")
        self.mana_key.set("2")
        self.interval.set(0.12)
        self.hysteresis.set(8)
        self.life_region_label.config(text="Vida: não calibrada")
        self.mana_region_label.config(text="Mana: não calibrada")
        self.save_config()
        self.status.config(text="Padrões restaurados", fg="#94a3b8")

    def read_orb(self, sct, region, kind):
        if region is None:
            return None
        raw = np.array(sct.grab({"left": region.left, "top": region.top,
                                 "width": region.width, "height": region.height}))
        bgr = cv2.cvtColor(raw, cv2.COLOR_BGRA2BGR)
        hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
        h, w = hsv.shape[:2]
        yy, xx = np.ogrid[:h, :w]
        # Máscara elíptica interna para ignorar os cantos da seleção.
        ellipse = ((xx - (w-1)/2) / max(w*0.47, 1))**2 + ((yy-(h-1)/2)/max(h*0.47,1))**2 <= 1
        if kind == "life":
            mask = ((hsv[:,:,0] <= 12) | (hsv[:,:,0] >= 170)) & (hsv[:,:,1] >= 65) & (hsv[:,:,2] >= 35)
        else:
            mask = (hsv[:,:,0] >= 88) & (hsv[:,:,0] <= 135) & (hsv[:,:,1] >= 55) & (hsv[:,:,2] >= 35)
        # Estima preenchimento pela proporção de pixels da cor do recurso.
        valid = int(np.count_nonzero(ellipse))
        colored = int(np.count_nonzero(mask & ellipse))
        if valid == 0:
            return None
        return max(0.0, min(100.0, colored / valid * 100.0))

    def start(self):
        if not self.life_region or not self.mana_region:
            messagebox.showwarning("Calibração necessária", "Selecione as regiões de vida e mana antes de iniciar.")
            return
        if not self.life_key.get().strip() or not self.mana_key.get().strip():
            messagebox.showwarning("Teclas", "Informe as teclas dos frascos.")
            return
        self.running = True
        self.last_life_trigger = False
        self.last_mana_trigger = False
        self.start_btn.config(state="disabled")
        self.stop_btn.config(state="normal")
        self.status.config(text="Status: monitorando orbes", fg="#86efac")
        self.worker = threading.Thread(target=self.loop, daemon=True)
        self.worker.start()

    def stop(self):
        self.running = False
        self.start_btn.config(state="normal")
        self.stop_btn.config(state="disabled")
        self.status.config(text="Status: parado", fg="#94a3b8")

    def loop(self):
        with mss.mss() as sct:
            while self.running:
                try:
                    life = self.read_orb(sct, self.life_region, "life")
                    mana = self.read_orb(sct, self.mana_region, "mana")
                    self.last_life, self.last_mana = life, mana
                    self.root.after(0, self.update_display, life, mana)
                    if life is not None:
                        threshold = float(self.life_threshold.get())
                        if life <= threshold and not self.last_life_trigger:
                            pyautogui.press(self.life_key.get().strip())
                            self.last_life_trigger = True
                        elif life >= threshold + int(self.hysteresis.get()):
                            self.last_life_trigger = False
                    if mana is not None:
                        threshold = float(self.mana_threshold.get())
                        if mana <= threshold and not self.last_mana_trigger:
                            pyautogui.press(self.mana_key.get().strip())
                            self.last_mana_trigger = True
                        elif mana >= threshold + int(self.hysteresis.get()):
                            self.last_mana_trigger = False
                    time.sleep(max(0.05, float(self.interval.get())))
                except Exception as exc:
                    self.root.after(0, lambda e=str(exc): self.status.config(text=f"Erro: {e}", fg="#fca5a5"))
                    time.sleep(0.5)

    def update_display(self, life, mana):
        for data, card, name in ((life, self.life_card, "Vida"), (mana, self.mana_card, "Mana")):
            value, detail = card
            if data is None:
                value.config(text="--%")
                detail.config(text="Sem leitura")
            else:
                value.config(text=f"{data:.0f}%")
                detail.config(text="Limite atingido" if data <= (self.life_threshold.get() if name == "Vida" else self.mana_threshold.get()) else "Normal")

    def close(self):
        self.stop()
        self.save_config()
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    app = AutoFlaskApp(root)
    root.mainloop()

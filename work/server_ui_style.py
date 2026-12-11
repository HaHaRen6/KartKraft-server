"""Rounded Tk surfaces for the launcher, using the bundled runtime."""
import tkinter as tk


def _rounded_polygon(canvas, left, top, right, bottom, radius, **colors):
    return canvas.create_polygon(
        left, top+radius, left, top, left+radius, top,
        right-radius, top, right, top, right, top+radius,
        right, bottom-radius, right, bottom, right-radius, bottom,
        left+radius, bottom, left, bottom, left, bottom-radius,
        smooth=True, splinesteps=20, **colors)


class SoftCard(tk.Frame):
    def __init__(self, parent, *, scale, canvas_bg, fill, border='', shadow=False, padx=12, pady=9):
        super().__init__(parent, bg=canvas_bg)
        self.radius = max(6, round(13*scale))
        self.fill, self.border, self.shadow = fill, border, shadow
        self.last_size = None
        self.background = tk.Canvas(self, bg=canvas_bg, bd=0, highlightthickness=0, takefocus=False)
        self.background.place(x=0, y=0, relwidth=1, relheight=1)
        self.content = tk.Frame(self, bg=fill)
        self.content.pack(fill='both', expand=True, padx=padx, pady=(pady, pady+(4 if shadow else 0)))
        self.bind('<Configure>', self._draw)

    def _draw(self, event):
        width, height = event.width, event.height
        if self.last_size == (width,height):
            return
        self.last_size=(width,height)
        bottom = height-(5 if self.shadow else 1)
        if min(width, bottom) < 4:
            return
        radius = min(self.radius, (min(width, bottom)-2)//2)
        canvas = self.background
        canvas.delete('all')
        if self.shadow:
            _rounded_polygon(canvas, 2, 4, width-2, height-1, radius, fill='#e8eef8', outline='')
            _rounded_polygon(canvas, 1, 3, width-1, height-3, radius, fill='#dfe7f3', outline='')
        _rounded_polygon(canvas, 1, 1, width-1, bottom, radius,
                         fill=self.fill, outline=self.border)

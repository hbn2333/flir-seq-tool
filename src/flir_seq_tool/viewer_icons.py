"""Small line icons for the viewer, independent of installed symbol fonts."""

from matplotlib.patches import PathPatch
from matplotlib.path import Path
from matplotlib.transforms import Affine2D


# Polylines on a 24-unit grid. Each subpath starts a new stroke.
_STROKES = {
    "open": (((2, 19), (2, 5), (9, 5), (11, 8), (20, 8), (20, 10)),
             ((2, 19), (5, 11), (22, 11), (19, 19), (2, 19))),
    "check": (((4, 12), (9, 17), (20, 6)),),
    "reset": (((3, 5), (3, 11), (9, 11)),
              ((3, 11), (6, 6), (11, 4), (16, 5), (20, 9), (20, 15),
               (16, 19), (11, 20), (6, 18))),
    "crop": (((6, 2), (6, 18), (22, 18)), ((2, 6), (18, 6), (18, 22))),
    "save": (((3, 3), (16, 3), (21, 8), (21, 21), (3, 21), (3, 3)),
             ((8, 3), (8, 9), (15, 9), (15, 3)), ((7, 21), (7, 14), (17, 14), (17, 21))),
    "grid": (((3, 4), (21, 4), (21, 20), (3, 20), (3, 4)),
             ((3, 9), (21, 9)), ((3, 15), (21, 15)), ((10, 9), (10, 20))),
    "layers": (((2, 8), (12, 3), (22, 8), (12, 13), (2, 8)),
               ((2, 12), (12, 17), (22, 12)), ((2, 16), (12, 21), (22, 16))),
    "video": (((3, 5), (16, 5), (16, 19), (3, 19), (3, 5)),
              ((16, 10), (22, 7), (22, 17), (16, 14))),
    "close": (((5, 5), (19, 19)), ((5, 19), (19, 5))),
    "scale": (((9, 14), (9, 5), (10, 3), (13, 3), (14, 5), (14, 14),
               (16, 17), (15, 20), (12, 22), (9, 21), (7, 18), (9, 14)),
              ((11.5, 10), (11.5, 18)), ((17, 6), (20, 6)), ((17, 10), (19, 10))),
}


class LineIcon(PathPatch):
    """Anchor in axes/figure coordinates but draw square at any aspect ratio."""

    def __init__(self, name, xy, anchor, color):
        path = Path.make_compound_path(*(Path(points) for points in _STROKES[name]))
        super().__init__(path, fill=False, edgecolor=color, capstyle="round",
                         joinstyle="round", clip_on=False, zorder=3)
        self.xy, self.anchor = xy, anchor
        self.set_in_layout(False)

    def draw(self, renderer):
        x, y = self.anchor.transform(self.xy)
        size = renderer.points_to_pixels(12 * self.scale) / 24
        self.set_transform(Affine2D().translate(-12, -12).scale(size, -size).translate(x, y))
        self.set_linewidth(1.05 * self.scale)
        super().draw(renderer)

    scale = 1

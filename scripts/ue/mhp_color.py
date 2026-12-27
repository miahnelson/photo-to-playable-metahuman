"""Shared stock hair shader estimates for the UE tracker and offline swatch review."""


def luma(c): return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]
def chroma(c): return max(c) - min(c)


def hair_params(rgb):
    """Epic hair shader: hairMelanin (1 = black), hairRedness, WhiteAmount (gray/white). Anchored on the stock default (0.8 / 0.25 renders dark brown, luma about 50); black photos (luma under 40) go to 0.95 and up."""
    L_ = luma(rgb)
    pts = [(15, 1.0), (35, 0.96), (55, 0.8), (90, 0.55), (130, 0.35), (175, 0.15), (215, 0.03)]
    mel = pts[-1][1]
    if L_ <= pts[0][0]: mel = pts[0][1]
    else:
        for (a, ma), (b, mb) in zip(pts, pts[1:]):
            if a <= L_ <= b: mel = ma + (mb - ma) * (L_ - a) / (b - a); break
    red = max(0.0, min(1.0, (rgb[0] - rgb[1]) / (sum(rgb) + 1e-6) * 1.7))
    white = 0.0
    if L_ > 100 and chroma(rgb) / (max(rgb) + 1e-6) < 0.12: white = max(0.0, min(1.0, (L_ - 100) / 120.0)); mel = 0.1
    return {"hairMelanin": round(mel, 3), "hairRedness": round(red, 3), "WhiteAmount": round(white, 3)}

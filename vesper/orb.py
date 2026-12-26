"""The orb: liquid sapphire inside a glass sphere, drawn by a shader on its own thread.

Drawing off the window thread keeps it smooth, and the windows quick, even
when another program has the graphics card busy.
"""

from __future__ import annotations

import logging
import math
import threading
import time

from PySide6.QtCore import QPointF, Qt, QThread, Signal
from PySide6.QtGui import (QColor, QImage, QOffscreenSurface, QOpenGLContext, QPainter, QPen, QRadialGradient,
                           QSurfaceFormat, QVector2D, QVector3D)
from PySide6.QtOpenGL import (QOpenGLFramebufferObject, QOpenGLShader, QOpenGLShaderProgram,
                              QOpenGLVertexArrayObject)

log = logging.getLogger("vesper.orb")

# state: light, middle, deep colour; flow speed, inner glow, halo, comet ring, sound waves, brightness
LOOKS: dict[str, tuple] = {
    "loading":   ("#c7cfdc", "#3d5488", "#0a1330", 0.55, 0.25, 0.30, 0.75, 0.0, 0.85),
    "idle":      ("#7fa2ea", "#2a4fa8", "#081130", 0.16, 0.12, 0.20, 0.0, 0.0, 0.72),
    "listening": ("#d3e3ff", "#4c8dff", "#10297a", 0.42, 0.45, 0.50, 0.0, 1.0, 1.05),
    "thinking":  ("#e4edff", "#4c8dff", "#16256f", 1.15, 0.55, 0.48, 1.0, 0.0, 1.05),
    "deep":      ("#f0eaff", "#6a78ff", "#1c1763", 1.55, 0.75, 0.62, 1.0, 0.0, 1.10),
    "acting":    ("#c4fff3", "#2fa8d8", "#0b2c69", 0.95, 0.50, 0.48, 0.55, 0.0, 1.05),
    "watching":  ("#ffd9df", "#7d8cff", "#2a1240", 0.30, 0.55, 0.50, 0.0, 1.0, 1.05),
    "speaking":  ("#ffffff", "#6ea4ff", "#1a43b8", 0.80, 0.62, 0.60, 0.0, 1.0, 1.06),
    "problem":   ("#ffe0b0", "#c98343", "#34181c", 0.25, 0.30, 0.38, 0.0, 0.0, 0.95),
}

_VERT = """#version 330 core
void main() { vec2 p = vec2((gl_VertexID << 1) & 2, gl_VertexID & 2); gl_Position = vec4(p * 2.0 - 1.0, 0.0, 1.0); }"""

_FRAG = """#version 330 core
out vec4 frag;
uniform vec2 res; uniform float t, flow, level, core, halo, ring, spin, waves, bright;
uniform vec3 cA, cB, cC;

float hash(vec3 p) { p = fract(p * vec3(.1031, .1030, .0973)); p += dot(p, p.yxz + 33.33); return fract((p.x + p.y) * p.z); }
float noise(vec3 p) {
  vec3 i = floor(p), f = fract(p); f = f * f * f * (f * (f * 6. - 15.) + 10.);
  return mix(mix(mix(hash(i), hash(i + vec3(1,0,0)), f.x), mix(hash(i + vec3(0,1,0)), hash(i + vec3(1,1,0)), f.x), f.y),
             mix(mix(hash(i + vec3(0,0,1)), hash(i + vec3(1,0,1)), f.x), mix(hash(i + vec3(0,1,1)), hash(i + vec3(1,1,1)), f.x), f.y), f.z);
}
float sq(float x) { return x * x; }
float fbm(vec3 p) { float s = 0., a = .62; for (int i = 0; i < 3; i++) { s += a * noise(p); p = p * 1.92 + 7.1; a *= .34; } return s / .903; }
mat2 rot(float a) { float c = cos(a), s = sin(a); return mat2(c, -s, s, c); }

// One veil of silk seen at some depth inside the sphere.
float veil(vec3 q, float seed, out float body) {
  q.xz *= rot(flow * .55 + seed); q.xy *= rot(flow * .21 - seed);
  float w = noise(q * .95 + vec3(0., flow * .35, seed));
  float v = fbm(q * vec3(.80, 1.25, .80) + 1.55 * w + vec3(flow * .22, seed, -flow * .16));
  body = smoothstep(.22, .78, v);
  float fold = clamp(1. - abs(v - .5) * 4.2, 0., 1.);                          // a soft fold with one bright crease
  return .55 * fold * fold + .45 * pow(fold, 9.);
}

void main() {
  vec2 uv = (gl_FragCoord.xy - .5 * res) / (.5 * min(res.x, res.y));
  float len = length(uv), px = 2.2 / min(res.x, res.y);
  vec2 dir = uv / max(len, 1e-4);
  float R = .445 + .012 * sin(t * 1.1) + .030 * level;
  float edge = R + (.005 + .030 * level) * (noise(vec3(dir * 1.5, t * .9)) - .5) * 2.;
  vec3 col = vec3(0.); float alpha = 0.;

  // around the sphere: light, sound waves, a comet
  float d = len - edge, fade = smoothstep(1., .62, len);
  float glow = halo * (1. + 1.3 * level) * (.55 * exp(-max(d, 0.) * 6.5) + .30 * exp(-max(d, 0.) * 22.)) * fade;
  col += mix(cB, cA, .25 * exp(-max(d, 0.) * 30.)) * glow; alpha += glow;
  for (int k = 0; k < 3; k++) {
    float f = fract(t * .42 + float(k) / 3.), rr = R + .03 + f * .40;
    float a = waves * level * .62 * f * (1. - f) * (1. - f) * 4. * exp(-sq((len - rr) / (.007 + .034 * f))) * fade;
    col += cA * a; alpha += a;
  }
  if (ring > .002) {
    float a0 = atan(uv.y, uv.x);
    for (int k = 0; k < 2; k++) {
      float rr = R + .105 + .045 * float(k), s = k == 0 ? 1. : -.62;
      float a = fract((s > 0. ? a0 - spin : spin * .62 - a0) / 6.28318 + float(k) * .4);
      float tail = pow(a, k == 0 ? 3.2 : 5.) * smoothstep(1., .975, a), w = mix(.0035, .0095, tail);
      float line = ring * tail * (k == 0 ? 1. : .5) * exp(-sq((len - rr) / w));
      line += ring * (k == 0 ? .30 : .12) * tail * tail * exp(-sq((len - rr) / .045));
      col += mix(cB, cA, tail) * line; alpha += line;
    }
  }

  // the sphere
  float inside = smoothstep(px, -px, d);
  if (inside > 0.) {
    vec2 p = uv / edge; float z = sqrt(max(0., 1. - dot(p, p))); vec3 n = vec3(p, z);
    float b1, b2, b3;
    vec3 back = vec3(p * 1.25, -z * .8), mid = vec3(p * 1.05, z * .35), front = n * .92;
    float s3 = veil(back, 4.7, b3), s2 = veil(mid * 1.1, 2.3, b2), s1 = veil(front, 0., b1);
    vec3 g = mix(cC * .55, cC, b3) + cB * .22 * s3;
    g = mix(g, cB * .92, b2 * .62) + cB * .55 * s2;
    g = mix(g, mix(cB, cA, .35), b1 * .34) + cA * .62 * s1;
    g += mix(cB, cA, .7) * core * (1. + .9 * level) * exp(-dot(p - vec2(.05, -.10), p - vec2(.05, -.10)) * 3.8) * .52;
    g *= mix(.50, 1.12, smoothstep(-1.05, .75, p.y + .22 * p.x * -1.));        // light from above, left
    float fres = pow(1. - z, 2.4);
    g = mix(g, g * .55, smoothstep(.50, .86, length(p)) * .55);                // glass thickens toward the rim
    g += mix(cB, cA, .55) * fres * (.62 + .5 * smoothstep(-.6, .9, p.y));
    g += cB * .40 * pow(max(0., dot(n, normalize(vec3(.35, -.92, .10)))), 5.); // light leaving at the bottom
    vec3 L = normalize(vec3(-.42, .66, .62));
    float sp = pow(max(0., dot(n, L)), 90.) * .95 + pow(max(0., dot(n, L)), 14.) * .20;
    float bow = smoothstep(.045, .0, abs(length(p - vec2(0., -.05)) - .86)) * smoothstep(.45, .95, dot(normalize(p), normalize(vec2(-.45, .9))));
    g += vec3(1.) * (sp + bow * .28);
    g *= bright;
    g = g / (1. + max(vec3(0.), g - .85) * .75);                                // keep highlights from clipping
    col = mix(col, g, inside); alpha = mix(alpha, 1., inside);
  }
  alpha = clamp(alpha, 0., 1.);
  col = clamp(col, 0., 1.);
  col += (hash(vec3(gl_FragCoord.xy, fract(t) * 91.)) - .5) / 255. * step(.004, alpha);
  frag = vec4(min(col, vec3(alpha)), alpha);
}"""


def _rgb(c: str) -> list[float]:
    q = QColor(c)
    return [q.redF(), q.greenF(), q.blueF()]


class Orb(QThread):
    """Draws pictures of the orb and hands each to the window that shows it."""

    frame = Signal(QImage)

    def __init__(self, size: int = 156, scale: float = 1.0, calm: bool = False) -> None:
        super().__init__()
        self.px = round(size * scale)
        self.scale = scale
        self.calm = calm  # Windows is set to show fewer animations
        self.state, self.level, self.visible = "loading", 0.0, True
        self._wake, self._stop = threading.Event(), False
        self.surface = QOffscreenSurface()
        fmt = QSurfaceFormat()
        fmt.setVersion(3, 3)
        fmt.setProfile(QSurfaceFormat.CoreProfile)
        self.surface.setFormat(fmt)
        self.surface.create()
        self.now = self._look("loading")
        self.t = self.flow = self.spin = self.shown = 0.0

    @staticmethod
    def _look(state: str) -> list[float]:
        a, b, c, *rest = LOOKS.get(state, LOOKS["idle"])
        return _rgb(a) + _rgb(b) + _rgb(c) + list(rest)

    def set_state(self, s: str) -> None:
        self.state = s
        self._wake.set()

    def set_visible(self, on: bool) -> None:
        self.visible = on
        self._wake.set()

    def stop(self) -> None:
        self._stop = True
        self._wake.set()
        self.wait(2000)

    # -- time ------------------------------------------------------------
    def step(self, dt: float) -> None:
        """Move every quantity smoothly toward what the state asks for."""
        k = 1 - math.exp(-dt / 0.28)
        self.now = [x + (y - x) * k for x, y in zip(self.now, self._look(self.state))]
        goal = min(1.0, self.level * 7.5) ** 0.8
        self.shown += (goal - self.shown) * (1 - math.exp(-dt / (0.045 if goal > self.shown else 0.22)))
        self.level *= math.exp(-dt / 0.12)
        slow = 0.3 if self.calm else 1.0
        self.t += dt * slow
        self.flow += dt * slow * self.now[9] * (1 + 1.5 * self.shown)
        self.spin += dt * slow * (1.2 + 2.6 * self.now[9])

    def _pause(self) -> float:
        if not self.visible:
            return 5.0
        if self.calm:
            return 0.08
        if self.state in ("idle", "problem") and self.shown < 0.02:
            return 0.05
        return 0.016 if self.shown > 0.02 or self.state != "listening" else 0.028

    # -- drawing ---------------------------------------------------------
    def run(self) -> None:
        try:
            draw = self._open_gl()
        except Exception as e:  # noqa: BLE001 - no usable graphics driver
            log.warning("orb without shader: %s", e)
            draw = self._simple
        last = time.perf_counter()
        while not self._stop:
            t0 = time.perf_counter()
            self.step(min(0.1, t0 - last))
            last = t0
            if self.visible:
                self.frame.emit(draw())
            self._wake.wait(max(0.004, self._pause() - (time.perf_counter() - t0)))
            self._wake.clear()

    def _open_gl(self):
        ctx = QOpenGLContext()
        ctx.setFormat(self.surface.format())
        if not ctx.create() or not ctx.makeCurrent(self.surface):
            raise RuntimeError("no OpenGL context")
        gl = ctx.functions()
        prog = QOpenGLShaderProgram()
        ok = prog.addShaderFromSourceCode(QOpenGLShader.Vertex, _VERT) and \
            prog.addShaderFromSourceCode(QOpenGLShader.Fragment, _FRAG) and prog.link()
        if not ok:
            raise RuntimeError(prog.log())
        vao = QOpenGLVertexArrayObject()
        vao.create()
        fbo = QOpenGLFramebufferObject(self.px, self.px)
        names = ("speed", "core", "halo", "ring", "waves", "bright")
        self._keep = (ctx, prog, vao, fbo)

        def draw() -> QImage:
            fbo.bind()
            gl.glViewport(0, 0, self.px, self.px)
            gl.glClearColor(0, 0, 0, 0)
            gl.glClear(0x4000)
            prog.bind()
            v = self.now
            prog.setUniformValue("res", QVector2D(self.px, self.px))
            for name, i in (("cA", 0), ("cB", 3), ("cC", 6)):
                prog.setUniformValue(name, QVector3D(*v[i:i + 3]))
            for name, x in [("t", self.t % 3600), ("flow", self.flow), ("spin", self.spin), ("level", self.shown)] + \
                    [(n, v[9 + i]) for i, n in enumerate(names) if n != "speed"]:
                prog.setUniformValue1f(name, float(x))
            vao.bind()
            gl.glDrawArrays(4, 0, 3)
            vao.release()
            img = fbo.toImage()  # premultiplied, top row first
            fbo.release()
            img.setDevicePixelRatio(self.scale)
            return img

        return draw

    def _simple(self) -> QImage:
        """The same orb with plain gradients, for a PC without OpenGL 3.3."""
        n, v = self.px, self.now
        a, b, c = (QColor.fromRgbF(*v[i:i + 3]) for i in (0, 3, 6))
        img = QImage(n, n, QImage.Format_ARGB32_Premultiplied)
        img.fill(Qt.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        m, r = QPointF(n / 2, n / 2), n * (0.222 + 0.02 * self.shown)
        g = QRadialGradient(m, n / 2)
        h = QColor(b)
        h.setAlphaF(min(1.0, v[11]))
        g.setColorAt(r / (n / 2), h)
        h.setAlphaF(0)
        g.setColorAt(1, h)
        p.setBrush(g)
        p.drawEllipse(m, n / 2, n / 2)
        g = QRadialGradient(m + QPointF(-r * 0.35, -r * 0.45), r * 1.7)
        for at, col in ((0, a), (0.45, b), (1, c)):
            g.setColorAt(at, col)
        p.setBrush(g)
        p.drawEllipse(m, r, r)
        if v[12] > 0.05:
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(a, n * 0.012, Qt.SolidLine, Qt.RoundCap))
            q = r * 1.24
            p.drawArc(int(m.x() - q), int(m.y() - q), int(2 * q), int(2 * q), int(self.spin * 57.3 * 16) % 5760, 90 * 16)
        p.end()
        img.setDevicePixelRatio(self.scale)
        return img

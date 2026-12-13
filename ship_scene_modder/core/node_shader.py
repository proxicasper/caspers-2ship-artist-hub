"""Translate a Blender material's nodes into a program the Artist Hub engine runs in the game.

The result is the text of a `<texture path>_nodes` resource: a list of statements in the
language the engine's OpenGL, DirectX and Metal shaders share, and the images they read
(see include/fast/NodeMaterials.h in the engine). No bpy here: anything shaped like a
Blender node tree works.
"""

import ast
import math
import struct

MAX_IMAGES = 8
HEADER = "SHIPNODES 1"

# A node with one of these names or labels gives the game's own value instead of Blender's.
GAME_VALUES = {
    "sun direction": ("v", "nodeSun"),
    "sun rotation": ("v", "ndRotationUp(nodeSun)"),
    "sun color": ("c", "ndLinear(nodeCA)"),
    "sun colour": ("c", "ndLinear(nodeCA)"),
    "ambient color": ("c", "ndLinear(nodeAmbient)"),
    "ambient colour": ("c", "ndLinear(nodeAmbient)"),
    "time": ("f", "nodeTime"),
}

WRAP = {"REPEAT": "repeat", "MIRROR": "mirror", "EXTEND": "clamp", "CLIP": "clamp"}


class NodeShaderError(ValueError):
    """A node the game can't run."""


def number(value):
    value = float(value)
    if not math.isfinite(value):
        raise NodeShaderError("a value is not a number")
    text = f"{value:.8f}".rstrip("0")
    return text + "0" if text.endswith(".") else text


def vector(values):
    return "float3(" + ", ".join(number(v) for v in list(values)[:3]) + ")"


def _random(x, y):
    """Blender's random number for two numbers: Bob Jenkins's lookup3 hash of their bits."""
    mask = 0xFFFFFFFF

    def turn(value, by):
        return ((value << by) | (value >> (32 - by))) & mask

    start = 0xDEADBF04
    a, b = ((start + struct.unpack("<I", struct.pack("<f", value))[0]) & mask for value in (x, y))
    c = start
    for _round in range(2):
        c = ((c ^ b) - turn(b, 14 if _round == 0 else 24)) & mask
        if _round == 1:
            break
        a = ((a ^ c) - turn(c, 11)) & mask
        b = ((b ^ a) - turn(a, 25)) & mask
        c = ((c ^ b) - turn(b, 16)) & mask
        a = ((a ^ c) - turn(c, 4)) & mask
        b = ((b ^ a) - turn(a, 14)) & mask
    return c / mask


def noise_offset(seed, size):
    """Where Blender looks for another, unrelated piece of the same noise."""
    return "float4(" + ", ".join(
        number(100.0 + 100.0 * _random(seed, axis)) if axis < size else "0.0" for axis in range(4)) + ")"


class Closure:
    """A surface: how much of it is lit (`lit`), what it's made of (colour, normal, roughness and
    metal, multiplied by `lit` once mixed), the light it gives off and how see-through it is."""

    def __init__(self, lit="1.0", color="float3(0.0, 0.0, 0.0)", normal="float3(0.0, 0.0, 0.0)", rough="0.0",
                 metal="0.0", spec="0.0", glow="float3(0.0, 0.0, 0.0)", clear="0.0"):
        self.lit = lit
        self.color = color
        self.normal = normal
        self.rough = rough
        self.metal = metal
        self.spec = spec
        self.glow = glow
        self.clear = clear

    PARTS = (("lit", "float"), ("color", "float3"), ("normal", "float3"), ("rough", "float"), ("metal", "float"),
             ("spec", "float"), ("glow", "float3"), ("clear", "float"))


EMPTY = dict(lit="0.0")


def output_node(tree):
    """The Material Output the game uses: the active one, if it isn't for Cycles only."""
    outputs = [n for n in tree.nodes if n.type == "OUTPUT_MATERIAL" and getattr(n, "target", "ALL") != "CYCLES"]
    return next((n for n in outputs if getattr(n, "is_active_output", False)), outputs[0] if outputs else None)


class NodeShader:
    """`is_texture(node)` is true for image nodes showing the material's own texture as the game does."""

    def __init__(self, tree, is_texture=lambda node: False, character=False, fps=24.0):
        self.tree = tree
        self.is_texture = is_texture
        self.character = character
        self.fps = fps
        self.lines = []
        self.images = []  # (image, wrap)
        self.notes = []
        self.memo = {}
        self.soft = False  # reading heights, which need the texture without its pixel edges
        self.active = set()

    # --- building statements

    def note(self, text):
        if text not in self.notes:
            self.notes.append(text)

    def let(self, kind, expression):
        name = f"v{len(self.lines)}"
        self.lines.append(f"{kind} {name} = {expression};")
        return name

    def f(self, expression):
        return ("f", self.let("float", expression))

    def v(self, expression):
        return ("v", self.let("float3", expression))

    def c(self, expression):
        return ("c", self.let("float3", expression))

    @staticmethod
    def fail(node, why="can't run in the game"):
        label = getattr(node, "label", "") or getattr(node, "name", "")
        raise NodeShaderError(
            f"the {getattr(node, 'bl_label', node.type)!r} node ({label}) {why}. Bake it to an image, or remove it"
        )

    # --- values

    def as_float(self, value):
        kind, text = value
        if kind == "f":
            return text
        return f"ndLum({text})" if kind == "c" else f"dot({text}, float3(0.33333333, 0.33333333, 0.33333333))"

    def as_vector(self, value):
        kind, text = value
        return f"float3({text}, {text}, {text})" if kind == "f" else text

    def number_in(self, node, key, context):
        return self.as_float(self.read(node, key, context))

    def vector_in(self, node, key, context):
        return self.as_vector(self.read(node, key, context))

    @staticmethod
    def socket(node, key):
        if isinstance(key, int):
            return node.inputs[key]
        for socket in node.inputs:
            if key in (getattr(socket, "identifier", None), socket.name):
                return socket
        raise NodeShaderError(f"the {node.type} node has no {key!r} input")

    @staticmethod
    def link(socket):
        for link in socket.links:
            if getattr(link, "is_valid", True) and not getattr(link, "is_muted", False):
                return link
        return None

    def read(self, node, key, context, default=None):
        """An input's value as (kind, expression): kind is f (number), v (vector) or c (colour)."""
        socket = self.socket(node, key)
        link = self.link(socket)
        if link is not None:
            kind, text = self.output(link.from_node, link.from_socket, context)
            wanted = {"VALUE": "f", "INT": "f", "BOOLEAN": "f", "VECTOR": "v", "RGBA": "c"}.get(socket.type)
            if wanted == "f" and kind != "f":
                return self.f(self.as_float((kind, text)))
            if wanted in ("v", "c") and kind == "f":
                return (wanted, self.let("float3", self.as_vector((kind, text))))
            return (wanted or kind, text)
        if default is not None:
            return default
        return self.constant(node, socket, context, "inputs", list(node.inputs).index(socket))

    def constant(self, node, socket, context, side, index):
        tree = context[0].node_tree if context else self.tree
        value = socket.default_value
        path = f'nodes["{node.name}"].{side}[{index}].default_value'
        if hasattr(value, "__len__"):
            parts = [self.driven(tree, path, i) or number(value[i]) for i in range(3)]
            return ("c" if socket.type == "RGBA" else "v", f"float3({', '.join(parts)})")
        return ("f", self.driven(tree, path, 0) or number(value))

    def driven(self, tree, path, index):
        """A driver that only uses the frame number, such as #frame/24, keeps moving in the game."""
        animation = getattr(tree, "animation_data", None)
        if animation is None:
            return None
        for curve in getattr(animation, "drivers", ()) or ():
            if curve.data_path == path and curve.array_index == index:
                try:
                    return "(" + self.python(ast.parse(curve.driver.expression, mode="eval").body) + ")"
                except (SyntaxError, NodeShaderError):
                    self.note(f"the driver {curve.driver.expression!r} is frozen: only 'frame' and plain sums can move")
        return None

    def python(self, part):
        if isinstance(part, ast.Constant) and isinstance(part.value, (int, float)):
            return number(part.value)
        if isinstance(part, ast.Name) and part.id in ("frame", "pi"):
            return f"(nodeTime * {number(self.fps)})" if part.id == "frame" else number(math.pi)
        if isinstance(part, ast.UnaryOp) and isinstance(part.op, (ast.USub, ast.UAdd)):
            return ("(0.0 - " if isinstance(part.op, ast.USub) else "(0.0 + ") + self.python(part.operand) + ")"
        if isinstance(part, ast.BinOp):
            a, b = self.python(part.left), self.python(part.right)
            for kind, text in ((ast.Add, f"({a} + {b})"), (ast.Sub, f"({a} - {b})"), (ast.Mult, f"({a} * {b})"),
                               (ast.Div, f"ndDiv({a}, {b})"), (ast.Mod, f"ndMod({a}, {b})"),
                               (ast.Pow, f"ndPow({a}, {b})")):
                if isinstance(part.op, kind):
                    return text
        if isinstance(part, ast.Call) and isinstance(part.func, ast.Name) and len(part.args) == 1 \
                and part.func.id in ("sin", "cos", "abs", "floor"):
            return f"{part.func.id}({self.python(part.args[0])})"
        raise NodeShaderError("unsupported driver")

    # --- nodes

    def output(self, node, socket, context):
        key = (tuple(id(c) if not hasattr(c, "as_pointer") else c.as_pointer() for c in context),
               node.name, getattr(socket, "identifier", socket.name))
        if key in self.memo:
            return self.memo[key]
        if key in self.active:
            self.fail(node, "is connected in a circle")
        self.active.add(key)
        result = self.node(node, socket, context)
        if isinstance(result, tuple) and not result[1].replace("_", "").isalnum():
            # Give every result a name, so that whatever uses it stays short.
            result = (result[0], self.let("float" if result[0] == "f" else "float3", result[1]))
        self.active.discard(key)
        self.memo[key] = result
        return result

    def node(self, node, socket, context):
        for name in (getattr(node, "label", ""), node.name):
            if name and name.strip().lower() in GAME_VALUES:
                return GAME_VALUES[name.strip().lower()]
        if getattr(node, "mute", False):
            for link in getattr(node, "internal_links", ()):
                if link.to_socket == socket:
                    return self.read(node, list(node.inputs).index(link.from_socket), context)
            return ("f", "0.0")
        method = getattr(self, "do_" + node.type.lower(), None)
        if method is None:
            self.fail(node)
        result = method(node, socket, context)
        if result is None:
            self.fail(node, f"can't give its {socket.name!r} output to the game")
        return result

    def do_reroute(self, node, socket, context):
        link = self.link(node.inputs[0])
        return self.output(link.from_node, link.from_socket, context) if link else ("f", "0.0")

    def do_group(self, node, socket, context):
        if node.node_tree is None:
            self.fail(node, "is empty")
        outputs = [n for n in node.node_tree.nodes if n.type == "GROUP_OUTPUT"]
        inner = next((n for n in outputs if getattr(n, "is_active_output", False)), outputs[0] if outputs else None)
        if inner is None:
            self.fail(node, "has no output")
        return self.read_any(inner, socket.identifier, (node,) + context)

    def do_group_input(self, node, socket, context):
        return self.read_any(context[0], socket.identifier, context[1:])

    def read_any(self, node, key, context):
        """An input that may carry a surface as well as a value."""
        if self.socket(node, key).type == "SHADER":
            return self.surface(node, key, context)
        return self.read(node, key, context)

    def do_value(self, node, socket, context):
        return self.constant(node, node.outputs[0], context, "outputs", 0)

    do_rgb = do_value

    def do_math(self, node, socket, context):
        op = node.operation
        count = 1 if op in ("SQRT", "INVERSE_SQRT", "ABSOLUTE", "EXPONENT", "SIGN", "ROUND", "FLOOR", "CEIL", "TRUNC",
                            "FRACT", "SINE", "COSINE", "TANGENT", "ARCSINE", "ARCCOSINE", "ARCTANGENT", "SINH", "COSH",
                            "TANH", "RADIANS", "DEGREES") else \
            3 if op in ("MULTIPLY_ADD", "COMPARE", "SMOOTH_MIN", "SMOOTH_MAX", "WRAP") else 2
        a, b, c = [self.number_in(node, i, context) for i in range(count)] + ["0.0"] * (3 - count)
        table = {
            "ADD": f"{a} + {b}", "SUBTRACT": f"{a} - {b}", "MULTIPLY": f"{a} * {b}", "DIVIDE": f"ndDiv({a}, {b})",
            "MULTIPLY_ADD": f"{a} * {b} + {c}", "POWER": f"ndPow({a}, {b})",
            "LOGARITHM": f"{a} > 0.0 && {b} > 0.0 ? ndDiv(log(max({a}, 0.0000001)), log(max({b}, 0.0000001))) : 0.0",
            "SQRT": f"sqrt(max({a}, 0.0))", "INVERSE_SQRT": f"{a} > 0.0 ? 1.0 / sqrt(max({a}, 0.0000001)) : 0.0", "ABSOLUTE": f"abs({a})",
            "EXPONENT": f"exp({a})", "MINIMUM": f"min({a}, {b})", "MAXIMUM": f"max({a}, {b})",
            "LESS_THAN": f"{a} < {b} ? 1.0 : 0.0", "GREATER_THAN": f"{a} > {b} ? 1.0 : 0.0",
            "SIGN": f"{a} > 0.0 ? 1.0 : {a} < 0.0 ? -1.0 : 0.0",
            "COMPARE": f"abs({a} - {b}) <= max({c}, 0.00001) ? 1.0 : 0.0",
            "SMOOTH_MIN": self.smooth_min(a, b, c), "SMOOTH_MAX": f"0.0 - ({self.smooth_min(f'(0.0 - {a})', f'(0.0 - {b})', c)})",
            "ROUND": f"floor({a} + 0.5)", "FLOOR": f"floor({a})", "CEIL": f"ceil({a})",
            "TRUNC": f"{a} < 0.0 ? ceil({a}) : floor({a})", "FRACT": f"{a} - floor({a})",
            "MODULO": f"{a} < 0.0 ? 0.0 - ndMod(0.0 - {a}, abs({b})) : ndMod({a}, abs({b}))",
            "FLOORED_MODULO": f"ndMod({a}, {b})", "WRAP": f"{c} + ndMod({a} - {c}, {b} - {c})",
            "SNAP": f"floor(ndDiv({a}, {b}) + 0.000001) * {b}",
            "PINGPONG": f"{b} == 0.0 ? 0.0 : abs(ndMod({a} - {b}, {b} * 2.0) - {b})",
            "SINE": f"sin({a})", "COSINE": f"cos({a})", "TANGENT": f"tan({a})",
            "ARCSINE": f"asin(clamp({a}, -1.0, 1.0))", "ARCCOSINE": f"acos(clamp({a}, -1.0, 1.0))",
            "ARCTANGENT": f"atan({a})", "ARCTAN2": f"atan2({a}, {b})",
            "SINH": f"(exp({a}) - exp(0.0 - {a})) * 0.5", "COSH": f"(exp({a}) + exp(0.0 - {a})) * 0.5",
            "TANH": f"1.0 - 2.0 / (exp(clamp(2.0 * {a}, -60.0, 60.0)) + 1.0)",
            "RADIANS": f"{a} * 0.01745329", "DEGREES": f"{a} * 57.2957795",
        }
        if op not in table:
            self.fail(node, f"uses {op!r}, which can't run in the game")
        return self.f(f"saturate({table[op]})" if node.use_clamp else table[op])

    @staticmethod
    def smooth_min(a, b, c):
        h = f"max({c} - abs({a} - {b}), 0.0)"
        return f"min({a}, {b}) - ({c} == 0.0 ? 0.0 : {h} * {h} * {h} / ({c} * {c} * {c}) * {c} / 6.0)"

    def do_vect_math(self, node, socket, context):
        op = node.operation
        count = 1 if op in ("LENGTH", "SCALE", "NORMALIZE", "FLOOR", "CEIL", "FRACTION", "ABSOLUTE", "SINE", "COSINE",
                            "TANGENT", "SIGN", "ROUND") else 3 if op in ("MULTIPLY_ADD", "FACEFORWARD", "WRAP") else 2
        a, b, c = [self.vector_in(node, i, context) for i in range(count)] + [""] * (3 - count)
        scale = self.number_in(node, "Scale", context) if op in ("SCALE", "REFRACT") else "0.0"
        if op in ("DOT_PRODUCT", "DISTANCE", "LENGTH"):
            return self.f({"DOT_PRODUCT": f"dot({a}, {b})", "DISTANCE": f"length({a} - {b})", "LENGTH": f"length({a})"}[op])

        def each(function, *values):
            if not values[0].isalnum():
                values = tuple(self.let("float3", value) for value in values)
            return "float3(" + ", ".join(
                f"{function}(" + ", ".join(f"{value}.{axis}" for value in values) + ")" for axis in "xyz") + ")"

        simple = {
            "ADD": "{a} + {b}", "SUBTRACT": "{a} - {b}", "MULTIPLY": "{a} * {b}", "MULTIPLY_ADD": "{a} * {b} + {c}",
            "CROSS_PRODUCT": "cross({a}, {b})", "SCALE": "{a} * {s}", "NORMALIZE": "celUnit({a})",
            "PROJECT": "{b} * ndDiv(dot({a}, {b}), dot({b}, {b}))",
            "REFLECT": "{a} - 2.0 * dot({a}, celUnit({b})) * celUnit({b})",
            "FACEFORWARD": "dot({c}, {b}) < 0.0 ? {a} : {a} * -1.0",
            "FLOOR": "floor({a})", "CEIL": "ceil({a})", "FRACTION": "{a} - floor({a})", "ABSOLUTE": "abs({a})",
            "MINIMUM": "min({a}, {b})", "MAXIMUM": "max({a}, {b})", "SINE": "sin({a})", "COSINE": "cos({a})",
            "TANGENT": "tan({a})", "SIGN": "sign({a})", "ROUND": "floor({a} + 0.5)",
        }
        if op in simple:
            return self.v(simple[op].format(a=a, b=b, c=c, s=scale))
        if op == "DIVIDE":
            return self.v(each("ndDiv", a, b))
        if op == "MODULO":
            return self.v(each("ndMod", a, b))
        if op == "POWER":
            return self.v(each("ndPow", a, b))
        if op == "SNAP":
            return self.v(f"floor({each('ndDiv', a, b)} + 0.000001) * {b}")
        if op == "WRAP":
            return self.v(f"{c} + {each('ndMod', f'({a} - {c})', f'({b} - {c})')}")
        self.fail(node, f"uses {op!r}, which can't run in the game")

    def blend(self, node, mode, fac, a, b):
        left = f"(1.0 - {fac})"
        table = {
            "MIX": f"lerp({a}, {b}, {fac})", "ADD": f"{a} + {b} * {fac}", "SUBTRACT": f"{a} - {b} * {fac}",
            "MULTIPLY": f"{a} * ({left} + {b} * {fac})",
            "SCREEN": f"1.0 - ({left} + {fac} * (1.0 - {b})) * (1.0 - {a})",
            "DIFFERENCE": f"lerp({a}, abs({a} - {b}), {fac})",
            "EXCLUSION": f"max(lerp({a}, {a} + {b} - 2.0 * {a} * {b}, {fac}), float3(0.0, 0.0, 0.0))",
            "DARKEN": f"lerp({a}, min({a}, {b}), {fac})", "LIGHTEN": f"lerp({a}, max({a}, {b}), {fac})",
            "OVERLAY": f"lerp({a} * ({left} + 2.0 * {fac} * {b}), 1.0 - ({left} + 2.0 * {fac} * (1.0 - {b})) * (1.0 - {a}), "
                       f"step(float3(0.5, 0.5, 0.5), {a}))",
            "SOFT_LIGHT": f"{left} * {a} + {fac} * ((1.0 - {a}) * {b} * {a} + {a} * (1.0 - (1.0 - {b}) * (1.0 - {a})))",
            "LINEAR_LIGHT": f"{a} + {fac} * (2.0 * {b} - 1.0)",
            "DODGE": f"saturate({a} / max(1.0 - {fac} * {b}, float3(0.000001, 0.000001, 0.000001)))",
            "BURN": f"saturate(1.0 - (1.0 - {a}) / max({left} + {fac} * {b}, float3(0.000001, 0.000001, 0.000001)))",
            "DIVIDE": f"lerp({a}, {a} / max({b}, float3(0.000001, 0.000001, 0.000001)), "
                      f"{fac} * step(float3(0.000001, 0.000001, 0.000001), {b}))",
        }
        if mode in table:
            return table[mode]
        if mode in ("HUE", "SATURATION", "VALUE", "COLOR"):
            x, y = self.let("float3", f"ndToHsv({a})"), self.let("float3", f"ndToHsv({b})")
            made = {"HUE": f"float3({y}.x, {x}.y, {x}.z)", "SATURATION": f"float3({x}.x, {y}.y, {x}.z)",
                    "VALUE": f"float3({x}.x, {x}.y, {y}.z)", "COLOR": f"float3({y}.x, {y}.y, {x}.z)"}[mode]
            return f"lerp({a}, ndFromHsv({made}), {fac})"
        self.fail(node, f"uses the {mode!r} blend, which can't run in the game")

    def do_mix(self, node, socket, context):
        kind = node.data_type
        uniform = getattr(node, "factor_mode", "UNIFORM") == "UNIFORM" or kind != "VECTOR"
        fac = self.number_in(node, "Factor_Float", context) if uniform else self.vector_in(node, "Factor_Vector", context)
        if node.clamp_factor:
            fac = f"saturate({fac})"
        fac = self.let("float" if uniform else "float3", fac)
        if kind == "FLOAT":
            a, b = self.number_in(node, "A_Float", context), self.number_in(node, "B_Float", context)
            return self.f(f"lerp({a}, {b}, {fac})")
        if kind == "VECTOR":
            a, b = self.vector_in(node, "A_Vector", context), self.vector_in(node, "B_Vector", context)
            return self.v(f"lerp({a}, {b}, {fac})")
        if kind == "RGBA":
            a, b = self.vector_in(node, "A_Color", context), self.vector_in(node, "B_Color", context)
            result = self.blend(node, node.blend_type, fac, a, b)
            return self.c(f"saturate({result})" if node.clamp_result else result)
        self.fail(node, "mixes something that can't run in the game")

    def do_mix_rgb(self, node, socket, context):
        fac = self.let("float", f"saturate({self.number_in(node, 0, context)})")
        result = self.blend(node, node.blend_type, fac, self.vector_in(node, 1, context), self.vector_in(node, 2, context))
        return self.c(f"saturate({result})" if node.use_clamp else result)

    def do_valtorgb(self, node, socket, context):
        x = self.number_in(node, 0, context)
        ramp = node.color_ramp
        stops = sorted(((e.position, tuple(e.color)) for e in ramp.elements), key=lambda s: s[0])
        alpha = socket.name == "Alpha"
        if ramp.color_mode != "RGB":
            self.note(f"a Color Ramp blends in {ramp.color_mode}; the game blends in RGB")
        if ramp.interpolation in ("CARDINAL", "B_SPLINE"):
            self.note("a Color Ramp's smooth interpolation is drawn as straight lines")

        def colour(stop):
            return number(stop[1][3]) if alpha else vector(stop[1])

        result = colour(stops[0])
        for before, after in zip(stops, stops[1:]):
            width = after[0] - before[0]
            if ramp.interpolation == "CONSTANT" or width < 1e-6:
                t = f"step({number(after[0])}, {x})"
            else:
                t = f"saturate(({x} - {number(before[0])}) * {number(1.0 / width)})"
                if ramp.interpolation == "EASE":
                    t = self.let("float", t)
                    t = f"{t} * {t} * (3.0 - 2.0 * {t})"
            result = self.let("float" if alpha else "float3", f"lerp({result}, {colour(after)}, {t})")
        return ("f" if alpha else "c", result)

    def curve(self, mapping, curve, x, points=24):
        """A curve as straight lines between evenly spaced points."""
        low = min(p.location[0] for p in curve.points)
        high = max(p.location[0] for p in curve.points)
        values = [mapping.evaluate(curve, low + (high - low) * i / points) for i in range(points + 1)]
        if all(abs(v - (low + (high - low) * i / points)) < 1e-4 for i, v in enumerate(values)) and low <= 0 and high >= 1:
            return x
        x = self.let("float", x)
        scaled = self.let("float", f"({x} - {number(low)}) * {number(points / max(high - low, 1e-6))}")
        result = number(values[0])
        for start in range(0, points, 6):
            steps = " + ".join(
                f"saturate({scaled} - {number(i)}) * ({number(values[i + 1] - values[i])})"
                for i in range(start, min(start + 6, points))
            )
            result = self.let("float", f"{result} + {steps}")
        return result

    def do_curve_float(self, node, socket, context):
        fac, x = self.number_in(node, 0, context), self.number_in(node, 1, context)
        return self.f(f"lerp({x}, {self.curve(node.mapping, node.mapping.curves[0], x)}, {fac})")

    def do_curve_rgb(self, node, socket, context):
        fac = self.number_in(node, 0, context)
        c = self.let("float3", self.vector_in(node, 1, context))
        curves = node.mapping.curves
        parts = [self.curve(node.mapping, curves[i], self.curve(node.mapping, curves[3], f"{c}.{axis}"))
                 for i, axis in enumerate("xyz")]
        return self.c(f"lerp({c}, float3({', '.join(parts)}), {fac})")

    def do_curve_vec(self, node, socket, context):
        fac = self.number_in(node, 0, context)
        c = self.let("float3", self.vector_in(node, 1, context))
        parts = [self.curve(node.mapping, node.mapping.curves[i], f"{c}.{axis}") for i, axis in enumerate("xyz")]
        return self.v(f"lerp({c}, float3({', '.join(parts)}), {fac})")

    def do_hue_sat(self, node, socket, context):
        hue, sat, value, fac = (self.number_in(node, k, context) for k in ("Hue", "Saturation", "Value", "Fac"))
        return self.c(f"ndHueSat({self.vector_in(node, 'Color', context)}, {hue}, {sat}, {value}, {fac})")

    def do_brightcontrast(self, node, socket, context):
        c, bright, contrast = (self.vector_in(node, 0, context), self.number_in(node, 1, context), self.number_in(node, 2, context))
        return self.c(f"max({c} * (1.0 + {contrast}) + {bright} - {contrast} * 0.5, float3(0.0, 0.0, 0.0))")

    def do_gamma(self, node, socket, context):
        c, g = self.let("float3", self.vector_in(node, 0, context)), self.number_in(node, 1, context)
        return self.c(f"float3(ndPow({c}.x, {g}), ndPow({c}.y, {g}), ndPow({c}.z, {g}))")

    def do_invert(self, node, socket, context):
        fac, c = self.number_in(node, 0, context), self.vector_in(node, 1, context)
        return self.c(f"lerp({c}, 1.0 - {c}, {fac})")

    def do_rgbtobw(self, node, socket, context):
        return self.f(f"ndLum({self.vector_in(node, 0, context)})")

    def do_clamp(self, node, socket, context):
        x, low, high = (self.number_in(node, i, context) for i in range(3))
        if node.clamp_type == "RANGE":
            return self.f(f"clamp({x}, min({low}, {high}), max({low}, {high}))")
        return self.f(f"min(max({x}, {low}), {high})")

    def do_map_range(self, node, socket, context):
        if node.data_type != "FLOAT":
            self.fail(node, "maps vectors, which can't run in the game")
        x, a, b, c, d = (self.number_in(node, k, context) for k in ("Value", "From Min", "From Max", "To Min", "To Max"))
        kind = node.interpolation_type
        if kind == "LINEAR":
            result = self.let("float", f"ndMapRange({x}, {a}, {b}, {c}, {d})")
            if node.clamp:
                result = f"clamp({result}, min({c}, {d}), max({c}, {d}))"
            return self.f(result)
        t = self.let("float", f"ndMapRange({x}, {a}, {b}, 0.0, 1.0)")
        if kind == "STEPPED":
            steps = self.number_in(node, "Steps", context)
            t = self.let("float", f"ndDiv(floor({t} * ({steps} + 1.0)), {steps})")
            return self.f(f"lerp({c}, {d}, saturate({t}))" if node.clamp else f"lerp({c}, {d}, {t})")
        t = self.let("float", f"saturate({t})")
        shape = f"{t} * {t} * (3.0 - 2.0 * {t})" if kind == "SMOOTHSTEP" else \
            f"{t} * {t} * {t} * ({t} * ({t} * 6.0 - 15.0) + 10.0)"
        return self.f(f"lerp({c}, {d}, {shape})")

    # --- taking vectors and colours apart

    def part(self, node, socket, context, source):
        name = self.output_vector(node, context, source)
        index = list(node.outputs).index(socket)
        return ("f", f"{name}.{'xyz'[index]}") if index < 3 else ("f", "1.0")

    def output_vector(self, node, context, source):
        key = ("parts", tuple(id(c) if not hasattr(c, "as_pointer") else c.as_pointer() for c in context), node.name)
        if key not in self.memo:
            self.memo[key] = self.let("float3", source)
        return self.memo[key]

    def do_sepxyz(self, node, socket, context):
        return self.part(node, socket, context, self.vector_in(node, 0, context))

    do_seprgb = do_sepxyz

    def do_combxyz(self, node, socket, context):
        return self.v("float3(" + ", ".join(self.number_in(node, i, context) for i in range(3)) + ")")

    def do_combrgb(self, node, socket, context):
        return self.c(self.do_combxyz(node, socket, context)[1])

    def do_separate_color(self, node, socket, context):
        color = self.vector_in(node, 0, context)
        if node.mode == "HSL":
            self.fail(node, "separates HSL, which can't run in the game; use HSV")
        return self.part(node, socket, context, color if node.mode == "RGB" else f"ndToHsv({color})")

    def do_combine_color(self, node, socket, context):
        color = self.do_combxyz(node, socket, context)[1]
        if node.mode == "HSL":
            self.fail(node, "combines HSL, which can't run in the game; use HSV")
        return self.c(color if node.mode == "RGB" else f"ndFromHsv({color})")

    # --- where things are

    def do_tex_coord(self, node, socket, context):
        name = socket.name
        if name == "UV":
            return ("v", "float3(nodeUV, 0.0)")
        if name == "Normal":
            return ("v", "nodeN")
        if name == "Reflection":
            return self.v("2.0 * dot(nodeN, nodeI) * nodeN - nodeI")
        if name == "Object":
            if self.character:
                self.note("Object coordinates don't follow a moving character; the UV map is used instead")
                return ("v", "float3(nodeUV, 0.0)")
            return ("v", "nodeP")
        if name == "Generated":
            self.note("Generated coordinates don't exist in the game; the UV map is used instead")
            return ("v", "float3(nodeUV, 0.0)")
        return None

    def do_uvmap(self, node, socket, context):
        return ("v", "float3(nodeUV, 0.0)")

    def do_new_geometry(self, node, socket, context):
        return {
            "Position": ("v", "nodeP"), "Normal": ("v", "nodeN"), "True Normal": ("v", "nodeN"),
            "Tangent": ("v", "nodeT"), "Incoming": ("v", "nodeI"), "Backfacing": ("f", "1.0 - nodeFront"),
            "Pointiness": ("f", "0.5"), "Random Per Island": ("f", "0.5"),
        }.get(socket.name)

    def do_object_info(self, node, socket, context):
        return {"Location": ("v", "float3(0.0, 0.0, 0.0)"), "Color": ("c", "float3(1.0, 1.0, 1.0)"),
                "Random": ("f", "0.5")}.get(socket.name, ("f", "1.0" if socket.name == "Alpha" else "0.0"))

    def do_light_path(self, node, socket, context):
        return ("f", "1.0" if socket.name == "Is Camera Ray" else "0.0")

    def do_vertex_color(self, node, socket, context):
        # The game multiplies its painted light in by itself.
        return ("c", "float3(1.0, 1.0, 1.0)") if socket.type == "RGBA" else ("f", "1.0")

    def do_attribute(self, node, socket, context):
        self.note("Attribute nodes read as white in the game")
        return ("f", "1.0") if socket.type == "VALUE" else ("c", "float3(1.0, 1.0, 1.0)")

    def do_ambient_occlusion(self, node, socket, context):
        return ("c", self.vector_in(node, "Color", context)) if socket.name == "Color" else ("f", "1.0")

    def normal_in(self, node, key, context):
        """A Normal input: the surface's own when nothing is connected."""
        value = self.as_vector(self.read(node, key, context, ("v", "nodeN")))
        return value if value == "nodeN" else self.let("float3", f"celUnit({value})")

    def do_normal_map(self, node, socket, context):
        strength = self.number_in(node, "Strength", context)
        c = self.let("float3", f"{self.vector_in(node, 'Color', context)} * 2.0 - 1.0")
        if node.space in ("WORLD", "BLENDER_WORLD", "OBJECT", "BLENDER_OBJECT"):
            if node.space.startswith("BLENDER"):
                c = f"float3({c}.x, 0.0 - {c}.y, 0.0 - {c}.z)"
            return self.v(f"celUnit(lerp(nodeN, {c}, saturate({strength})))")
        # Blender's V goes up the image and the game's goes down.
        return self.v(f"celUnit((nodeT * {c}.x - nodeB * {c}.y) * {strength} + nodeN * lerp(1.0, {c}.z, saturate({strength})))")

    def do_bump(self, node, socket, context):
        strength, distance = self.number_in(node, "Strength", context), self.number_in(node, "Distance", context)
        # Heights are read apart from everything else: the same nodes may show the sharp texture too.
        memo, soft = self.memo, self.soft
        self.memo, self.soft = {}, True
        height = self.number_in(node, "Height", context)
        self.memo, self.soft = memo, soft
        height = self.let("float", f"{height} * {distance}" + (" * -1.0" if node.invert else ""))
        normal = self.normal_in(node, "Normal", context)
        return self.v(f"ndBump({normal}, ddx(nodeP), ddy(nodeP), ddx({height}), ddy({height}), {strength})")

    def do_normal(self, node, socket, context):
        direction = vector(node.outputs[0].default_value)
        if socket.name == "Dot":
            return self.f(f"dot({self.vector_in(node, 0, context)}, {direction})")
        return ("v", direction)

    def do_mapping(self, node, socket, context):
        kind = node.vector_type
        v = self.vector_in(node, "Vector", context)
        turn, scale = self.vector_in(node, "Rotation", context), self.vector_in(node, "Scale", context)
        move = self.vector_in(node, "Location", context) if kind in ("POINT", "TEXTURE") else None
        if kind == "POINT":
            return self.v(f"ndEuler({v} * {scale}, {turn}) + {move}")
        safe = self.let("float3", scale)
        divided = f"float3(ndDiv(1.0, {safe}.x), ndDiv(1.0, {safe}.y), ndDiv(1.0, {safe}.z))"
        if kind == "TEXTURE":
            return self.v(f"ndEulerBack({v} - {move}, {turn}) * {divided}")
        if kind == "VECTOR":
            return self.v(f"ndEuler({v} * {scale}, {turn})")
        return self.v(f"celUnit(ndEuler({v} * {divided}, {turn}))")

    def do_vector_rotate(self, node, socket, context):
        kind = node.rotation_type
        center = self.vector_in(node, "Center", context)
        v = f"({self.vector_in(node, 'Vector', context)} - {center})"
        if kind == "EULER_XYZ":
            function = "ndEulerBack" if node.invert else "ndEuler"
            return self.v(f"{function}({v}, {self.vector_in(node, 'Rotation', context)}) + {center}")
        axis = {"X_AXIS": "float3(1.0, 0.0, 0.0)", "Y_AXIS": "float3(0.0, 1.0, 0.0)", "Z_AXIS": "float3(0.0, 0.0, 1.0)"}.get(kind)
        axis = axis or self.vector_in(node, "Axis", context)
        angle = self.number_in(node, "Angle", context)
        return self.v(f"ndRotate({v}, {axis}, {'-1.0' if node.invert else '1.0'} * {angle}) + {center}")

    def do_vect_transform(self, node, socket, context):
        v = self.let("float3", self.vector_in(node, 0, context))
        spaces = ["WORLD" if s == "OBJECT" else s for s in (node.convert_from, node.convert_to)]
        if self.character and "OBJECT" in (node.convert_from, node.convert_to):
            self.note("Object space is treated as world space on characters")
        if spaces[0] == spaces[1]:
            return ("v", v)
        # The camera's own directions, as seen from this point.
        forward = self.let("float3", "nodeI * -1.0")
        right = self.let("float3", f"celUnit(cross({forward}, float3(0.0, 0.0, 1.0)))")
        up = self.let("float3", f"cross({right}, {forward})")
        if spaces[0] == "CAMERA":
            result = f"{right} * {v}.x + {up} * {v}.y + {forward} * {v}.z"
        else:
            result = f"float3(dot({v}, {right}), dot({v}, {up}), dot({v}, {forward}))"
        return self.v(f"celUnit({result})" if node.vector_type == "NORMAL" else result)

    def do_layer_weight(self, node, socket, context):
        blend, normal = self.number_in(node, "Blend", context), self.normal_in(node, "Normal", context)
        if socket.name == "Facing":
            return self.f(f"ndFacing({normal}, nodeI, {blend})")
        return self.f(f"ndFresnel({normal}, nodeI, 1.0 / max(1.0 - {blend}, 0.00001))")

    def do_fresnel(self, node, socket, context):
        ior, normal = self.number_in(node, "IOR", context), self.normal_in(node, "Normal", context)
        return self.f(f"ndFresnel({normal}, nodeI, max({ior}, 0.00001))")

    # --- textures

    def coordinates(self, node, context):
        if self.link(self.socket(node, "Vector")) is None:
            if node.type != "TEX_IMAGE":
                self.note(f"a {getattr(node, 'bl_label', node.type)} without coordinates uses the UV map in the game")
            return "float3(nodeUV, 0.0)"
        return self.vector_in(node, "Vector", context)

    def do_tex_image(self, node, socket, context):
        alpha = socket.name == "Alpha"
        if node.image is None:
            return ("f", "1.0") if alpha else ("c", "float3(0.0, 0.0, 0.0)")
        if self.is_texture(node):
            own = "nodeTextureSoft" if self.soft else "nodeTexture"
            return ("f", f"{own}.a") if alpha else ("c", f"{own}.rgb")
        if getattr(node, "projection", "FLAT") != "FLAT":
            self.fail(node, f"uses {node.projection.title()} projection, which can't run in the game")
        key = (node.image.name, WRAP.get(node.extension, "repeat"))
        index = next((i for i, (image, wrap) in enumerate(self.images) if (image.name, wrap) == key), None)
        if index is None:
            index = len(self.images)
            if index == MAX_IMAGES:
                raise NodeShaderError(f"it uses more than {MAX_IMAGES} images besides its own texture")
            self.images.append((node.image, key[1]))
        memo = ("image", index, tuple(id(c) if not hasattr(c, "as_pointer") else c.as_pointer() for c in context), node.name)
        if memo not in self.memo:
            uv = self.let("float3", self.coordinates(node, context))
            at = self.let("float2", f"float2({uv}.x, 1.0 - {uv}.y)")
            self.memo[memo] = self.let("float4", f"nodeImage{index}({at})")
        texel = self.memo[memo]
        if alpha:
            return ("f", f"{texel}.a")
        raw = node.image.colorspace_settings.name in ("Non-Color", "Raw", "Linear Rec.709", "Linear")
        return ("c", f"{texel}.rgb" if raw else f"ndLinear({texel}.rgb)")

    def do_tex_noise(self, node, socket, context):
        dims = node.noise_dimensions
        scale, detail, rough, lacunarity, distortion = (
            self.number_in(node, k, context) for k in ("Scale", "Detail", "Roughness", "Lacunarity", "Distortion"))
        if getattr(node, "noise_type", "FBM") != "FBM":
            self.note(f"a Noise Texture of type {node.noise_type} is drawn as plain noise")
        w = self.number_in(node, "W", context) if dims in ("1D", "4D") else "0.0"
        if dims == "1D":
            self.note("a 1D Noise Texture has a different pattern in the game")
            p, size = f"float4({w}, 0.5, 0.0, 0.0)", 2
        else:
            at = self.let("float3", self.coordinates(node, context))
            size = int(dims[0])
            p = f"float4({at}.x, {at}.y, {f'{at}.z' if size > 2 else '0.0'}, {w})"
        p = self.let("float4", f"{p} * {scale}")
        if distortion != "0.0":
            parts = [f"ndSpot({p} + {noise_offset(i, size)}, {size}.0)" if i < size else "0.0" for i in range(4)]
            p = self.let("float4", f"{p} + {distortion} * float4({', '.join(parts)})")
        even = "1.0" if getattr(node, "normalize", True) else "0.0"

        def layer(seed):
            at = p if seed is None else f"{p} + {noise_offset(size + seed, size)}"
            return f"ndNoise({at}, {size}.0, {detail}, {rough}, {lacunarity}, {even})"

        if socket.type == "RGBA":
            return self.c(f"float3({layer(None)}, {layer(0)}, {layer(1)})")
        return self.f(layer(None))

    def do_tex_white_noise(self, node, socket, context):
        self.note("a White Noise Texture has different random values in the game")
        p = self.coordinates(node, context) if node.noise_dimensions != "1D" else "float3(0.0, 0.0, 0.0)"
        if node.noise_dimensions in ("1D", "4D"):
            p = f"{p} + float3({self.number_in(node, 'W', context)}, 0.0, 0.0)"
        p = self.let("float3", f"floor(({p}) * 1024.0)")
        return self.c(f"ndRandom3({p})") if socket.type == "RGBA" else self.f(f"ndRandom({p})")

    def do_tex_voronoi(self, node, socket, context):
        if node.feature not in ("F1", "SMOOTH_F1") or node.voronoi_dimensions not in ("2D", "3D"):
            self.fail(node, "only works in the game as 2D or 3D, F1")
        if node.distance != "EUCLIDEAN" or node.feature != "F1":
            self.note("a Voronoi Texture is drawn as plain F1 with Euclidean distance")
        if any(self.socket(node, "Detail").links) or self.socket(node, "Detail").default_value > 0.0:
            self.note("a Voronoi Texture's Detail isn't drawn")
        scale = self.number_in(node, "Scale", context)
        key = ("voronoi", tuple(id(c) if not hasattr(c, "as_pointer") else c.as_pointer() for c in context), node.name)
        if key not in self.memo:
            p = self.let("float3", f"{self.coordinates(node, context)} * {scale}")
            random = self.number_in(node, "Randomness", context)
            flat = "1.0" if node.voronoi_dimensions == "2D" else "0.0"
            self.memo[key] = self.let("float4", f"ndVoronoi({p}, saturate({random}), {flat})")
        cell = self.memo[key]
        if socket.name == "Distance":
            return ("f", f"{cell}.w")
        if socket.name == "Color":
            return self.c(f"ndCell({cell}.xyz)")
        if socket.name == "Position":
            random = self.number_in(node, "Randomness", context)
            point = "ndCellFlat" if node.voronoi_dimensions == "2D" else "ndCell"
            return self.v(f"({cell}.xyz + {point}({cell}.xyz) * saturate({random})) * ndDiv(1.0, {scale})")
        return None

    def do_tex_wave(self, node, socket, context):
        p = self.let("float3", f"({self.coordinates(node, context)} * {self.number_in(node, 'Scale', context)} + 0.000001) * 0.999999")
        if node.wave_type == "BANDS":
            n = {"X": f"{p}.x * 20.0", "Y": f"{p}.y * 20.0", "Z": f"{p}.z * 20.0",
                 "DIAGONAL": f"({p}.x + {p}.y + {p}.z) * 10.0"}[node.bands_direction]
        else:
            keep = {"X": "float3(0.0, 1.0, 1.0)", "Y": "float3(1.0, 0.0, 1.0)", "Z": "float3(1.0, 1.0, 0.0)",
                    "SPHERICAL": "float3(1.0, 1.0, 1.0)"}[node.rings_direction]
            n = f"length({p} * {keep}) * 20.0"
        distortion = self.number_in(node, "Distortion", context)
        n = f"{n} + {self.number_in(node, 'Phase Offset', context)}"
        if distortion != "0.0":
            detail, size, rough = (self.number_in(node, k, context) for k in ("Detail", "Detail Scale", "Detail Roughness"))
            n += f" + {distortion} * (ndNoise(float4({p} * {size}, 0.0), 3.0, {detail}, {rough}, 2.0, 1.0) * 2.0 - 1.0)"
        shape = {"SIN": "0.0", "SAW": "1.0", "TRI": "2.0"}[node.wave_profile]
        value = self.let("float", f"ndWaveShape({n}, {shape})")
        return ("c", f"float3({value}, {value}, {value})") if socket.type == "RGBA" else ("f", value)

    def do_tex_checker(self, node, socket, context):
        p, scale = self.coordinates(node, context), self.number_in(node, "Scale", context)
        value = self.let("float", f"ndChecker({p} * {scale})")
        if socket.type != "RGBA":
            return ("f", value)
        a, b = self.vector_in(node, "Color1", context), self.vector_in(node, "Color2", context)
        return self.c(f"lerp({b}, {a}, {value})")

    def do_tex_gradient(self, node, socket, context):
        p = self.let("float3", self.coordinates(node, context))
        ball = f"max(0.999999 - length({p}), 0.0)"
        ease = f"saturate({p}.x)"
        text = {
            "LINEAR": f"{p}.x", "QUADRATIC": f"max({p}.x, 0.0) * max({p}.x, 0.0)",
            "EASING": f"{ease} * {ease} * (3.0 - 2.0 * {ease})", "DIAGONAL": f"({p}.x + {p}.y) * 0.5",
            "RADIAL": f"atan2({p}.y, {p}.x) / 6.2831853 + 0.5", "QUADRATIC_SPHERE": f"{ball} * {ball}", "SPHERICAL": ball,
        }[node.gradient_type]
        value = self.let("float", f"saturate({text})")
        return ("c", f"float3({value}, {value}, {value})") if socket.type == "RGBA" else ("f", value)

    # --- surfaces

    def surface(self, node, key, context):
        link = self.link(self.socket(node, key))
        if link is None:
            return Closure(**EMPTY)
        result = self.output(link.from_node, link.from_socket, context)
        # A colour connected to a shader input shines by itself, as in Blender.
        return result if isinstance(result, Closure) else Closure(lit="0.0", glow=self.as_vector(result))

    def combine(self, a, b, part_a, part_b):
        result = Closure()
        for part, kind in Closure.PARTS:
            setattr(result, part, self.let(kind, f"{getattr(a, part)} * {part_a} + {getattr(b, part)} * {part_b}"))
        result.mixed = True
        return result

    def do_mix_shader(self, node, socket, context):
        fac = self.let("float", f"saturate({self.number_in(node, 0, context)})")
        return self.combine(self.surface(node, 1, context), self.surface(node, 2, context), f"(1.0 - {fac})", fac)

    def do_add_shader(self, node, socket, context):
        return self.combine(self.surface(node, 0, context), self.surface(node, 1, context), "1.0", "1.0")

    def do_emission(self, node, socket, context):
        color, strength = self.vector_in(node, "Color", context), self.number_in(node, "Strength", context)
        return Closure(lit="0.0", glow=self.let("float3", f"{color} * {strength}"))

    do_background = do_emission

    def do_bsdf_transparent(self, node, socket, context):
        return Closure(lit="0.0", clear="1.0")

    def do_bsdf_diffuse(self, node, socket, context):
        return Closure(color=self.vector_in(node, "Color", context), normal=self.normal_in(node, "Normal", context), rough="1.0")

    def matte(self, node, socket, context):
        self.note(f"{getattr(node, 'bl_label', node.type)} is drawn as a matte surface")
        return self.do_bsdf_diffuse(node, socket, context)

    do_bsdf_translucent = do_subsurface_scattering = do_bsdf_sheen = do_bsdf_toon = matte

    def do_bsdf_glossy(self, node, socket, context):
        return Closure(color=self.vector_in(node, "Color", context), normal=self.normal_in(node, "Normal", context),
                       rough=self.number_in(node, "Roughness", context), metal="1.0", spec="1.0")

    do_bsdf_anisotropic = do_bsdf_glossy

    def do_bsdf_principled(self, node, socket, context):
        glow = self.number_in(node, "Emission Strength", context)
        if glow != "0.0":
            glow = self.let("float3", f"{self.vector_in(node, 'Emission Color', context)} * {glow}")
        else:
            glow = "float3(0.0, 0.0, 0.0)"
        made = Closure(
            color=self.vector_in(node, "Base Color", context), normal=self.normal_in(node, "Normal", context),
            rough=self.number_in(node, "Roughness", context), metal=self.number_in(node, "Metallic", context),
            spec="1.0", glow=glow)
        alpha = self.number_in(node, "Alpha", context)
        if alpha in ("1.0", "nodeTexture.a") or self.defines(alpha) == "nodeTexture.a":
            return made  # the game cuts out its own textures
        return self.combine(made, Closure(lit="0.0", clear="1.0"), f"saturate({alpha})", f"(1.0 - saturate({alpha}))")

    def defines(self, name):
        for line in self.lines:
            if line.split(" = ")[0].split(" ")[-1] == name:
                return line.split(" = ", 1)[1].rstrip(";")
        return None

    def do_shadertorgb(self, node, socket, context):
        key = ("rgb", tuple(id(c) if not hasattr(c, "as_pointer") else c.as_pointer() for c in context), node.name)
        if key not in self.memo:
            self.memo[key] = self.surface(node, 0, context)
        s = self.memo[key]
        if socket.name == "Alpha":
            return self.f(f"1.0 - {s.clear}")
        text = s.glow
        if s.lit != "0.0":
            unit = self.let("float3", f"celUnit({s.normal})")
            text += f" + nodeLight({unit}) * {s.color} * (1.0 - {s.metal})"
            if s.spec != "0.0":
                shine = self.let("float3", f"nodeShine({unit}, {s.rough})")
                text += f" + {shine} * {s.spec} * lerp(float3(0.04, 0.04, 0.04), {s.color}, {s.metal})"
        return self.c(text)

    # --- the whole material

    def program(self):
        """The statements, after `translate` has set everything the engine reads."""
        node = output_node(self.tree)
        if node is None:
            raise NodeShaderError("it has no Material Output")
        if getattr(getattr(self.tree, "animation_data", None), "action", None) is not None:
            self.note("keyframes on nodes don't play in the game; use a driver such as #frame/24 instead")
        surface = self.surface(node, "Surface", ())
        share = "1.0"
        if getattr(surface, "mixed", False):
            share = self.let("float", f"1.0 / max({surface.lit}, 0.0001)")
        for name, text in (("nodeLit", surface.lit), ("nodeGlow", surface.glow)):
            self.lines.append(f"{name} = {text};")
        if surface.lit != "0.0":
            self.lines.append(f"nodeColor = {surface.color} * {share};")
            self.lines.append(f"nodeNormal = {surface.normal};")
            self.lines.append(f"nodeRough = {surface.rough} * {share};")
            self.lines.append(f"nodeMetal = {surface.metal} * {share};")
        if surface.clear != "0.0":
            self.lines.append(f"nodeAlpha = saturate(1.0 - {surface.clear});")
            # Whatever is left after the cut-out is solid.
            self.lines.append("nodeLit = nodeLit / max(nodeAlpha, 0.0001);")
            self.lines.append("nodeGlow = nodeGlow / max(nodeAlpha, 0.0001);")
        return "\n".join(self.lines) + "\n"


def node_resource(program, images):
    """The resource's text. images: (texture resource path, wrap) in the order the program numbers them."""
    lines = [HEADER] + [f"image {path} {wrap}" for path, wrap in images]
    for path, _wrap in images:
        if any(c.isspace() for c in path):
            raise NodeShaderError(f"the image path {path!r} has a space in it")
    return ("\n".join(lines) + "\n---\n" + program).encode("ascii")

"""A loading bar for work that takes a while: ``Stepped`` operators do it in steps and let Blender draw in between."""

import time

import bpy

QUICK = 0.1  # seconds; what is done by then doesn't show a bar
_now = {}  # what is being done: "operator", "factor", "label"


def draw_loading(layout, *operators):
    """The bar, if one of these operators (their bl_idname) is at work."""
    if _now and _now["operator"] in operators:
        layout.progress(factor=_now["factor"], type="BAR", text=_now["label"])


def busy(*operators):
    """True while one of these operators (their bl_idname) is at work; with none given, while any is."""
    return bool(_now) and (not operators or _now["operator"] in operators)


def draw_any_loading(layout):
    """The bar of whatever is at work, wherever the panel is scrolled to."""
    if _now:
        layout.progress(factor=_now["factor"], type="BAR", text=_now["label"])


def finish(steps):
    """Run steps to the end at once; what they return."""
    while True:
        try:
            next(steps)
        except StopIteration as done:
            return done.value


def part(steps, start, end):
    """Steps as a part of longer ones, from ``start`` to ``end`` of them; what they return."""
    while True:
        try:
            factor, label, *slow = next(steps)
        except StopIteration as done:
            return done.value
        yield (start + (end - start) * factor, label, *slow)


def redraw_views():
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == "VIEW_3D":
                area.tag_redraw()


class Stepped:
    """For operators: ``steps(context)`` yields ``(fraction done, what comes next)``, with True behind it when that
    takes long, and returns what ``execute`` would. Nothing else can be changed in Blender meanwhile."""

    _steps = _timer = None

    def execute(self, context):
        return finish(self.steps(context))

    def invoke(self, context, _event):
        if bpy.app.background:
            return self.execute(context)
        if _now:
            return {"CANCELLED"}
        self._steps = self.steps(context)
        until = time.monotonic() + QUICK
        try:
            factor, label, *slow = next(self._steps)
            while not slow and time.monotonic() < until:
                factor, label, *slow = next(self._steps)
        except StopIteration as done:
            return done.value
        _now.update(operator=self.bl_idname, factor=factor, label=label)
        self._timer = context.window_manager.event_timer_add(0.01, window=context.window)
        context.window_manager.modal_handler_add(self)
        redraw_views()
        return {"RUNNING_MODAL"}

    def modal(self, context, event):
        if event.type != "TIMER":
            # A slider that is being dragged still has to hear that it was let go.
            moving = event.type == "MOUSEMOVE" or event.value == "RELEASE"
            return {"PASS_THROUGH"} if moving else {"RUNNING_MODAL"}
        try:
            factor, label, *_slow = next(self._steps)
        except StopIteration as done:
            self._end(context)
            return done.value
        except Exception:
            self._end(context)
            raise
        _now.update(factor=factor, label=label)
        redraw_views()
        return {"RUNNING_MODAL"}

    def cancel(self, context):
        """Blender closes or opens another file."""
        self._steps.close()
        self._end(context)

    def _end(self, context):
        _now.clear()
        context.window_manager.event_timer_remove(self._timer)
        redraw_views()

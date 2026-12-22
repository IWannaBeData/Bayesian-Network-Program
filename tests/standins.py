"""Stand-ins for Qt's file windows that are as strict as the real ones: a wrong kind of argument is an error."""


def strict(answer):
    def window(parent=None, title="", start="", *rest, **more):
        for x in (title, start) + (rest[:1] if rest else ()):
            if not isinstance(x, str):
                raise TypeError(f"A file window was opened with {x!r} where a text belongs")
        return answer(parent, title, start, *rest, **more)
    return staticmethod(window)

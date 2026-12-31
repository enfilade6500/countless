"""The window: a person plays with the keyboard, or plays a recorded run back.

It holds no rules. It draws what `observe` returns and changes a run only
through `Game.step`, and `Game.debug` for the playtest keys. `draw`,
`tiles`, `canvas`, `grounds`, `plants`, `keys` and `window` need pygame; the rest do not.
"""

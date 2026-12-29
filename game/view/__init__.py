"""The window: a person plays with the keyboard, or plays a recorded run back.

It holds no rules. It draws what `observe` returns and changes a run only
through `Game.step`, and `Game.debug` for the playtest keys. Only `draw`,
`tiles`, `keys` and `window` need pygame.
"""

Output demo.gif
Set FontSize 14
Set Width 1400
Set Height 660
Set Shell zsh
Set Theme "TokyoNight"
Set TypingSpeed 0.03
Set CursorBlink false
Set Margin 20
Set Padding 10

Type "PS1='$ '; unset VIRTUAL_ENV; clear"
Enter
Sleep 500ms

Type "uv run foundation validate"
Enter
Sleep 5s
Ctrl+l
Sleep 300ms

Type "uv run foundation flow-states --limit 2"
Enter
Sleep 4s
Ctrl+l
Sleep 300ms

Type "uv run foundation resume-flow flows/_template_flow.py --state-id aaa20025-c986-4ae3-8e13-3be54fa2c01f"
Enter
Sleep 16s
Ctrl+l
Sleep 300ms

Type "uv run pytest -q"
Enter
Sleep 18s
Sleep 1s

"""Open the most recent dated local screen. Never substitute the bundled example."""
from pathlib import Path
import webbrowser
root=Path(__file__).resolve().parent/'output'
files=sorted(root.glob('????-??-??/report.html'))
if not files:raise SystemExit('No local report yet. Run the screen first or check screen.log.')
print('Last saved report:',files[-1].parent.name)
webbrowser.open(files[-1].as_uri())

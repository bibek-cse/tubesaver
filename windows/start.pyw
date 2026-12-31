import os, sys, subprocess
from pathlib import Path
os.chdir(Path(__file__).resolve().parent)
# Keep the local server and its command-line tools out of the user's way.
sys.executable = str(Path.cwd() / 'python.exe')
class BackgroundProcess(subprocess.Popen):
    def __init__(self, *args, **kwargs):
        kwargs['creationflags'] = kwargs.get('creationflags', 0) | subprocess.CREATE_NO_WINDOW
        super().__init__(*args, **kwargs)
subprocess.Popen = BackgroundProcess
import tubesaver
tubesaver.main()

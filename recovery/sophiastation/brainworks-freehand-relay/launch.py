import pathlib,subprocess,sys
base=pathlib.Path.home()/"Brainworks-Freehand-Relay-Plugin"
py=base/".venv"/"Scripts"/"python.exe"
if not py.is_file() or not (base/"server.py").is_file():
    print("Freehand Relay backend is not installed on this machine",file=sys.stderr)
    raise SystemExit(1)
raise SystemExit(subprocess.call([str(py),"-B",str(base/"server.py")],cwd=str(base)))

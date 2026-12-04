import subprocess

def run(model_output):
    return subprocess.run(f"echo {model_output}", shell=True, capture_output=True)

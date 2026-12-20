
import requests
import os
import time

server_url = "http://127.0.0.1:8015/tts2"

prompt_wav = os.path.abspath('./1.wav')
text = "Hello, this is a remote TTS test."
save_wav = os.path.abspath(f'./1_out_{time.time()}.wav')

response = requests.post(
    server_url,
    files={
        "prompt_wav": (
            "reference.wav",
            open(prompt_wav, "rb"),
            "audio/wav"
        )
    },
    data={
        "text": text
    },
    timeout=300
)

if response.status_code == 200:
    with open(save_wav, "wb") as f:
        f.write(response.content)

    print("TTS completed.")
else:
    print("TTS failed:", response.status_code)
    print(response.text)

from __future__ import annotations

from pathlib import Path
from typing import Any

import soundfile
import torch
import torchaudio


def _save_with_soundfile(
    uri: str | Path,
    src: torch.Tensor,
    sample_rate: int,
    channels_first: bool = True,
    format: str | None = None,
    encoding: str | None = None,
    bits_per_sample: int | None = None,
    **_: Any,
) -> None:
    audio = src.detach().cpu().numpy()
    if channels_first and audio.ndim > 1:
        audio = audio.T

    if encoding == "PCM_F":
        subtype = "FLOAT"
    elif bits_per_sample == 24:
        subtype = "PCM_24"
    elif bits_per_sample == 32:
        subtype = "PCM_32"
    else:
        subtype = "PCM_16"

    soundfile.write(
        file=str(uri),
        data=audio,
        samplerate=sample_rate,
        subtype=subtype,
        format=format,
    )


torchaudio.save = _save_with_soundfile

from demucs.separate import main  # noqa: E402


if __name__ == "__main__":
    main()

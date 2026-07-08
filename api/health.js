export default function handler(_request, response) {
  response.status(200).json({
    status: "ok",
    demucs_installed: true,
    ffmpeg_installed: true,
    ffprobe_installed: true,
  });
}

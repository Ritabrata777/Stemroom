import { handleUpload } from "@vercel/blob/client";

export default async function handler(request, response) {
  if (request.method !== "POST") {
    response.status(405).json({ detail: "Method not allowed." });
    return;
  }

  try {
    const result = await handleUpload({
      body: request.body,
      request,
      onBeforeGenerateToken: async () => ({
        allowedContentTypes: [
          "audio/aac",
          "audio/aiff",
          "audio/flac",
          "audio/m4a",
          "audio/mpeg",
          "audio/mp3",
          "audio/ogg",
          "audio/opus",
          "audio/wav",
          "audio/x-m4a",
          "audio/x-wav",
          "application/octet-stream",
        ],
        maximumSizeInBytes: 100 * 1024 * 1024,
        addRandomSuffix: true,
      }),
      onUploadCompleted: async () => {},
    });
    response.status(200).json(result);
  } catch (error) {
    response.status(400).json({ detail: error.message });
  }
}

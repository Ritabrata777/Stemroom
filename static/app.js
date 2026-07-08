const dropZone = document.querySelector("#dropZone");
const fileInput = document.querySelector("#fileInput");
const selectedFilePanel = document.querySelector("#selectedFile");
const fileName = document.querySelector("#fileName");
const fileMeta = document.querySelector("#fileMeta");
const removeFileButton = document.querySelector("#removeFile");
const splitButton = document.querySelector("#splitButton");
const emptyState = document.querySelector("#emptyState");
const processingState = document.querySelector("#processingState");
const errorState = document.querySelector("#errorState");
const errorMessage = document.querySelector("#errorMessage");
const tryAgainButton = document.querySelector("#tryAgain");
const stemList = document.querySelector("#stemList");
const stemTemplate = document.querySelector("#stemTemplate");
const downloadAll = document.querySelector("#downloadAll");
const progressFill = document.querySelector("#progressFill");
const progressNumber = document.querySelector("#progressNumber");
const processingLabel = document.querySelector("#processingLabel");
const processingDetail = document.querySelector("#processingDetail");
const engineStatus = document.querySelector("#engineStatus");
const IS_VERCEL = window.location.hostname.endsWith(".vercel.app");
const API_BASE_URL = "";

const stemColors = {
  vocals: "vocals",
  drums: "drums",
  bass: "bass",
  guitar: "guitar",
  piano: "piano",
  other: "other",
};

let selectedFile = null;
let pollTimer = null;

function apiUrl(path) {
  if (/^https?:\/\//i.test(path)) return path;
  return `${API_BASE_URL}${path}`;
}

async function readResponse(response) {
  const text = await response.text();
  try {
    return JSON.parse(text);
  } catch {
    const timedOut =
      response.status === 504 || text.toLowerCase().includes("timed out");
    return {
      detail: timedOut
        ? "The online engine timed out. Try a shorter audio file."
        : "The online engine returned an unexpected error. Please try again.",
    };
  }
}

function refreshIcons() {
  if (window.lucide) {
    window.lucide.createIcons();
  }
}

function formatBytes(bytes) {
  if (bytes < 1024 * 1024) {
    return `${(bytes / 1024).toFixed(1)} KB`;
  }
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function selectFile(file) {
  if (!file) return;
  selectedFile = file;
  fileName.textContent = file.name;
  fileMeta.textContent = `${formatBytes(file.size)} · ${file.type || "AUDIO"}`;
  selectedFilePanel.hidden = false;
  splitButton.disabled = false;
  dropZone.querySelector("#dropTitle").textContent = "Change audio file";
  dropZone.querySelector("#dropSubtitle").textContent = "drop another track or browse";
}

function resetFile() {
  selectedFile = null;
  fileInput.value = "";
  selectedFilePanel.hidden = true;
  splitButton.disabled = true;
  dropZone.querySelector("#dropTitle").textContent = "Drop audio here";
  dropZone.querySelector("#dropSubtitle").textContent = "or choose a file";
}

function showView(view) {
  emptyState.hidden = view !== "empty";
  processingState.hidden = view !== "processing";
  errorState.hidden = view !== "error";
  stemList.hidden = view !== "results";
  downloadAll.hidden = view !== "results";
}

function setProgress(progress, detail, state) {
  const safeProgress = Math.max(0, Math.min(100, progress || 0));
  progressFill.style.width = `${safeProgress}%`;
  progressNumber.textContent = `${safeProgress}%`;
  processingDetail.textContent = detail || "Working on your track";
  processingLabel.textContent =
    state === "queued" ? "Waiting for engine" : "AI separation in progress";
}

function showError(message) {
  clearTimeout(pollTimer);
  errorMessage.textContent = message || "Something went wrong while splitting the track.";
  showView("error");
  splitButton.disabled = false;
}

function renderStems(job) {
  stemList.replaceChildren();
  job.stems.forEach((stem, index) => {
    const fragment = stemTemplate.content.cloneNode(true);
    const row = fragment.querySelector(".stem-row");
    const number = fragment.querySelector(".stem-number");
    const swatch = fragment.querySelector(".stem-swatch");
    const name = fragment.querySelector(".stem-name");
    const detection = fragment.querySelector(".stem-detection");
    const audio = fragment.querySelector(".stem-audio");
    const download = fragment.querySelector(".stem-download");

    row.dataset.stem = stem.name;
    number.textContent = String(index + 1).padStart(2, "0");
    swatch.classList.add(stemColors[stem.name] || "other");
    name.textContent = stem.name;
    detection.textContent = stem.detected ? "Source detected" : "No source detected";
    detection.classList.toggle("silent", !stem.detected);
    row.classList.toggle("silent", !stem.detected);
    audio.src = apiUrl(stem.audio_url);
    download.href = apiUrl(stem.download_url);
    download.setAttribute("download", "");

    stemList.appendChild(fragment);
  });

  downloadAll.href = apiUrl(job.download_url);
  downloadAll.setAttribute("download", "");
  showView("results");
  splitButton.disabled = false;
  refreshIcons();
}

async function pollJob(jobId) {
  try {
    const response = await fetch(apiUrl(`/api/jobs/${jobId}`), {
      cache: "no-store",
    });
    if (!response.ok) {
      throw new Error("The separation job could not be found.");
    }

    const job = await response.json();
    if (job.state === "done") {
      renderStems(job);
      return;
    }
    if (job.state === "error") {
      showError(job.error);
      return;
    }

    setProgress(job.progress, job.detail, job.state);
    pollTimer = setTimeout(() => pollJob(jobId), 1200);
  } catch (error) {
    showError(error.message);
  }
}

async function startSplit() {
  if (!selectedFile) return;

  splitButton.disabled = true;
  showView("processing");
  setProgress(1, "Sending audio to the local engine", "queued");

  if (IS_VERCEL) {
    await startHostedSplit();
    return;
  }

  const formData = new FormData();
  formData.append("file", selectedFile);

  try {
    const response = await fetch(apiUrl("/api/jobs"), {
      method: "POST",
      body: formData,
    });
    const body = await readResponse(response);
    if (!response.ok) {
      throw new Error(body.detail || "The upload could not be started.");
    }
    setProgress(body.progress, body.detail, body.state);
    pollJob(body.id);
  } catch (error) {
    showError(error.message);
  }
}

async function startHostedSplit() {
  let progressTimer = null;
  try {
    if (selectedFile.size > 100 * 1024 * 1024) {
      throw new Error("The online demo accepts audio files up to 100 MB.");
    }

    const { upload } = await import(
      "https://esm.sh/@vercel/blob@2.6.1/client?bundle"
    );
    const blob = await upload(`uploads/${selectedFile.name}`, selectedFile, {
      access: "public",
      handleUploadUrl: "/api/upload",
      multipart: selectedFile.size > 100 * 1024 * 1024,
      onUploadProgress: ({ percentage }) => {
        setProgress(
          Math.max(2, Math.round(percentage * 0.15)),
          "Uploading audio",
          "running",
        );
      },
    });

    let estimatedProgress = 18;
    setProgress(estimatedProgress, "Separating vocals and instruments", "running");
    progressTimer = setInterval(() => {
      estimatedProgress = Math.min(90, estimatedProgress + 1);
      setProgress(
        estimatedProgress,
        "Separating vocals and instruments",
        "running",
      );
    }, 2500);

    const response = await fetch("/api/process", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url: blob.url, filename: selectedFile.name }),
    });
    const body = await readResponse(response);
    if (!response.ok) {
      throw new Error(body.detail || "The hosted engine could not split this track.");
    }

    clearInterval(progressTimer);
    renderStems(body);
  } catch (error) {
    clearInterval(progressTimer);
    showError(error.message);
  }
}

async function checkEngine() {
  try {
    const response = await fetch(apiUrl("/api/health"), { cache: "no-store" });
    const health = await response.json();
    const ready =
      health.demucs_installed &&
      health.ffmpeg_installed &&
      health.ffprobe_installed;
    engineStatus.classList.toggle("ready", ready);
    engineStatus.classList.toggle("offline", !ready);
    engineStatus.querySelector("span:last-child").textContent = ready
      ? "Engine ready"
      : "Setup required";
  } catch {
    engineStatus.classList.add("offline");
    engineStatus.querySelector("span:last-child").textContent = "Engine offline";
  }
}

dropZone.addEventListener("click", () => fileInput.click());
fileInput.addEventListener("change", () => selectFile(fileInput.files[0]));
removeFileButton.addEventListener("click", resetFile);
splitButton.addEventListener("click", startSplit);
tryAgainButton.addEventListener("click", () => {
  showView("empty");
  splitButton.disabled = !selectedFile;
});

["dragenter", "dragover"].forEach((eventName) => {
  dropZone.addEventListener(eventName, (event) => {
    event.preventDefault();
    dropZone.classList.add("dragging");
  });
});

["dragleave", "drop"].forEach((eventName) => {
  dropZone.addEventListener(eventName, (event) => {
    event.preventDefault();
    dropZone.classList.remove("dragging");
  });
});

dropZone.addEventListener("drop", (event) => {
  const [file] = event.dataTransfer.files;
  selectFile(file);
});

refreshIcons();
checkEngine();

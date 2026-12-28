const MAX_RECORDING_SECONDS = 30;
const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const DEFAULT_TITLE = "Your assistant";
const WAITING_ACTIVITIES = ["is cooking", "is thinking", "is cooking up an answer"];
const WAITING_ACTIVITY_MS = 2600;
const TOOL_ACTIVITIES = {
  search_products: "is searching the products",
  search_orders: "is checking your orders",
  create_order: "is placing your order",
  cancel_order: "is cancelling the order",
  rag_search: "is looking it up",
};

class SseReader {
  static async read(response, onEvent) {
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, "\n");

      let end = buffer.indexOf("\n\n");
      while (end !== -1) {
        SseReader.dispatch(buffer.slice(0, end), onEvent);
        buffer = buffer.slice(end + 2);
        end = buffer.indexOf("\n\n");
      }
    }

    if (buffer.trim()) SseReader.dispatch(buffer, onEvent);
  }

  static dispatch(block, onEvent) {
    let event = "message";
    const data = [];

    for (const line of block.split("\n")) {
      if (line.startsWith("event:")) event = line.slice(6).trim();
      else if (line.startsWith("data:")) data.push(line.slice(5).trimStart());
    }

    if (data.length) onEvent(event, JSON.parse(data.join("\n")));
  }
}

class WavEncoder {
  static encode(audioBuffer) {
    const samples = WavEncoder.mixToMono(audioBuffer);
    const sampleRate = audioBuffer.sampleRate;
    const view = new DataView(new ArrayBuffer(44 + samples.length * 2));

    WavEncoder.writeText(view, 0, "RIFF");
    view.setUint32(4, 36 + samples.length * 2, true);
    WavEncoder.writeText(view, 8, "WAVE");
    WavEncoder.writeText(view, 12, "fmt ");
    view.setUint32(16, 16, true);
    view.setUint16(20, 1, true);
    view.setUint16(22, 1, true);
    view.setUint32(24, sampleRate, true);
    view.setUint32(28, sampleRate * 2, true);
    view.setUint16(32, 2, true);
    view.setUint16(34, 16, true);
    WavEncoder.writeText(view, 36, "data");
    view.setUint32(40, samples.length * 2, true);

    for (let i = 0; i < samples.length; i++) {
      const sample = Math.max(-1, Math.min(1, samples[i]));
      view.setInt16(44 + i * 2, sample < 0 ? sample * 0x8000 : sample * 0x7fff, true);
    }

    return new Blob([view], { type: "audio/wav" });
  }

  static mixToMono(audioBuffer) {
    const mono = new Float32Array(audioBuffer.length);
    for (let channel = 0; channel < audioBuffer.numberOfChannels; channel++) {
      const data = audioBuffer.getChannelData(channel);
      for (let i = 0; i < data.length; i++) mono[i] += data[i] / audioBuffer.numberOfChannels;
    }
    return mono;
  }

  static writeText(view, offset, text) {
    for (let i = 0; i < text.length; i++) view.setUint8(offset + i, text.charCodeAt(i));
  }

  static async fromBlob(blob) {
    const context = new AudioContext();
    try {
      const audioBuffer = await context.decodeAudioData(await blob.arrayBuffer());
      return WavEncoder.encode(audioBuffer);
    } finally {
      context.close();
    }
  }
}

class VoiceRecorder {
  constructor(onTick, onStop, onLevel) {
    this.onTick = onTick;
    this.onStop = onStop;
    this.onLevel = onLevel;
    this.recorder = null;
    this.timer = null;
    this.meter = null;
  }

  get isRecording() {
    return this.recorder !== null && this.recorder.state === "recording";
  }

  async start() {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    const chunks = [];
    const startedAt = Date.now();

    this.recorder = new MediaRecorder(stream);
    this.recorder.addEventListener("dataavailable", (event) => chunks.push(event.data));
    this.recorder.addEventListener("stop", () => {
      clearInterval(this.timer);
      this.stopMeter();
      stream.getTracks().forEach((track) => track.stop());
      this.onStop(new Blob(chunks, { type: this.recorder.mimeType }));
      this.recorder = null;
    });
    this.recorder.start();
    this.startMeter(stream);

    this.timer = setInterval(() => {
      const elapsed = (Date.now() - startedAt) / 1000;
      this.onTick(Math.min(elapsed / MAX_RECORDING_SECONDS, 1), Math.max(0, MAX_RECORDING_SECONDS - elapsed));
      if (elapsed >= MAX_RECORDING_SECONDS) this.stop();
    }, 100);
  }

  startMeter(stream) {
    const context = new AudioContext();
    const analyser = context.createAnalyser();
    analyser.fftSize = 1024;
    context.createMediaStreamSource(stream).connect(analyser);
    const samples = new Uint8Array(analyser.fftSize);

    const measure = () => {
      analyser.getByteTimeDomainData(samples);
      let sum = 0;
      for (const sample of samples) sum += ((sample - 128) / 128) ** 2;
      this.onLevel(Math.min(1, Math.sqrt(sum / samples.length) * 5));
      this.meter.frame = requestAnimationFrame(measure);
    };

    this.meter = { context, frame: requestAnimationFrame(measure) };
  }

  stopMeter() {
    if (this.meter === null) return;
    cancelAnimationFrame(this.meter.frame);
    this.meter.context.close();
    this.meter = null;
    this.onLevel(0);
  }

  stop() {
    if (this.isRecording) this.recorder.stop();
  }
}

class AgentOrb {
  constructor(element) {
    this.element = element;
    this.level = 0;
    this.target = 0;
    this.frame = null;
  }

  pulse(amount) {
    this.level = Math.max(this.level, amount);
    this.animate();
  }

  follow(level) {
    this.target = level;
    this.animate();
  }

  animate() {
    if (this.frame !== null) return;
    const step = () => {
      this.level = Math.max(this.target, this.level * 0.9);
      if (this.level < 0.005 && this.target === 0) {
        this.level = 0;
        this.frame = null;
      } else {
        this.frame = requestAnimationFrame(step);
      }
      this.element.style.setProperty("--level", this.level.toFixed(3));
    };
    this.frame = requestAnimationFrame(step);
  }
}

class AgentPresence {
  constructor() {
    this.root = document.body;
    this.titleElement = document.getElementById("agent-name");
    this.activityElement = document.getElementById("activity-text");
    this.orb = new AgentOrb(document.getElementById("orb"));
    this.timer = null;
  }

  setTitle(title) {
    const label = (title || "").trim() || DEFAULT_TITLE;
    this.titleElement.textContent = label;
    document.title = label;
  }

  show(activity, text) {
    clearInterval(this.timer);
    this.timer = null;
    this.root.dataset.activity = activity;
    this.swap(text, activity);
  }

  swap(text, activity = this.root.dataset.activity) {
    const label = activity === "idle" || activity === "error" ? text : `${text}…`;
    if (this.activityElement.textContent === label) return;
    this.activityElement.textContent = label;
    this.activityElement.classList.remove("roll");
    void this.activityElement.offsetWidth;
    this.activityElement.classList.add("roll");
  }

  recording() {
    this.show("recording", "is listening");
  }

  transcribing() {
    this.show("transcribing", "is transcribing your voice");
  }

  cooking() {
    let index = 0;
    this.show("cooking", WAITING_ACTIVITIES[index]);
    this.timer = setInterval(() => {
      index = (index + 1) % WAITING_ACTIVITIES.length;
      this.swap(WAITING_ACTIVITIES[index]);
    }, WAITING_ACTIVITY_MS);
  }

  usingTool(name) {
    this.show("tool", TOOL_ACTIVITIES[name] || "is working on it");
    this.orb.pulse(0.5);
  }

  writing() {
    if (this.root.dataset.activity !== "writing") this.show("writing", "is writing");
    this.orb.pulse(0.35);
  }

  ready() {
    this.show("idle", "is ready");
  }

  failed() {
    this.show("error", "hit a problem");
  }
}

class ChatApp {
  constructor() {
    this.app = document.getElementById("app");
    this.messages = document.getElementById("messages");
    this.empty = document.getElementById("empty");
    this.status = document.getElementById("status");
    this.form = document.getElementById("composer");
    this.text = document.getElementById("text");
    this.sendButton = document.getElementById("send");
    this.micButton = document.getElementById("mic");
    this.ids = document.getElementById("ids");
    this.conversationInput = document.getElementById("conversation-id");
    this.customerInput = document.getElementById("customer-id");
    this.presence = new AgentPresence();
    this.recorder = new VoiceRecorder(
      (progress, secondsLeft) => this.showRecordingProgress(progress, secondsLeft),
      (blob) => this.sendVoice(blob),
      (level) => this.presence.orb.follow(level),
    );
    this.busy = false;
  }

  start() {
    this.conversationInput.value = localStorage.getItem("conversation_id") || "";
    this.customerInput.value = localStorage.getItem("customer_id") || "";
    this.ids.open = !this.conversationInput.value || !this.customerInput.value;
    this.loadTitle();

    this.conversationInput.addEventListener("change", () => {
      this.saveIds();
      this.loadTitle();
    });
    this.customerInput.addEventListener("change", () => this.saveIds());
    this.form.addEventListener("submit", (event) => {
      event.preventDefault();
      this.sendText();
    });
    this.text.addEventListener("keydown", (event) => {
      if (event.key === "Enter" && !event.shiftKey) {
        event.preventDefault();
        this.sendText();
      }
    });
    this.text.addEventListener("input", () => this.fitTextBox());
    this.micButton.addEventListener("click", () => this.toggleRecording());
    this.empty.querySelectorAll(".suggestion").forEach((button) => {
      button.addEventListener("click", () => {
        this.text.value = button.dataset.text;
        this.sendText();
      });
    });
  }

  saveIds() {
    localStorage.setItem("conversation_id", this.conversationInput.value.trim());
    localStorage.setItem("customer_id", this.customerInput.value.trim());
  }

  readIds() {
    const conversationId = this.conversationInput.value.trim();
    const customerId = this.customerInput.value.trim();
    if (!UUID_PATTERN.test(conversationId) || !UUID_PATTERN.test(customerId)) {
      this.ids.open = true;
      this.setStatus("Enter a valid conversation ID and customer ID first.", true);
      return null;
    }
    this.saveIds();
    return { conversationId, customerId };
  }

  async loadTitle() {
    const conversationId = this.conversationInput.value.trim();
    this.presence.setTitle(localStorage.getItem(`assistant_title:${conversationId}`));
    if (!UUID_PATTERN.test(conversationId)) return;

    try {
      const conversation = await ChatApp.getJson(`/conversation/info?${new URLSearchParams({ conversation_id: conversationId })}`);
      const company = await ChatApp.getJson(`/company/info?${new URLSearchParams({ company_id: conversation.company_id })}`);
      this.rememberTitle(conversationId, `${company.name} Assistant`);
    } catch (error) {
      return;
    }
  }

  rememberTitle(conversationId, title) {
    localStorage.setItem(`assistant_title:${conversationId}`, title);
    if (this.conversationInput.value.trim() === conversationId) this.presence.setTitle(title);
  }

  useAgentName(name) {
    const conversationId = this.conversationInput.value.trim();
    if (!localStorage.getItem(`assistant_title:${conversationId}`)) this.presence.setTitle(name);
  }

  fitTextBox() {
    this.text.style.height = "auto";
    this.text.style.height = `${this.text.scrollHeight + 2}px`;
  }

  setStatus(text, isError = false) {
    this.status.textContent = text;
    this.status.classList.toggle("error", isError);
  }

  setBusy(busy) {
    this.busy = busy;
    this.sendButton.disabled = busy;
    this.micButton.disabled = busy;
    this.text.disabled = busy;
  }

  addBubble(role, text, pending = false) {
    this.empty.hidden = true;
    this.app.classList.add("chatting");
    const bubble = document.createElement("div");
    bubble.className = `bubble ${role}${pending ? " pending" : ""}`;
    bubble.dir = "auto";
    bubble.textContent = text;
    this.messages.append(bubble);
    this.scrollToEnd();
    return bubble;
  }

  addTypingBubble() {
    const bubble = this.addBubble("assistant", "", true);
    const dots = document.createElement("span");
    dots.className = "dots";
    dots.setAttribute("aria-hidden", "true");
    dots.append(document.createElement("i"), document.createElement("i"), document.createElement("i"));
    bubble.append(dots);
    return bubble;
  }

  writeToken(bubble, content) {
    if (bubble.classList.contains("pending")) {
      bubble.className = "bubble assistant streaming";
      bubble.textContent = "";
    }
    bubble.textContent += content;
    this.presence.writing();
    this.scrollToEnd();
  }

  finishAnswer(bubble, content) {
    bubble.className = "bubble assistant";
    bubble.dir = "auto";
    bubble.textContent = content;
    this.presence.ready();
    this.scrollToEnd();
  }

  showError(bubble, detail) {
    bubble.className = "bubble error";
    bubble.dir = "auto";
    bubble.textContent = detail;
    this.presence.failed();
    this.scrollToEnd();
  }

  scrollToEnd() {
    this.messages.scrollTop = this.messages.scrollHeight;
  }

  async sendText() {
    if (this.busy) return;
    const content = this.text.value.trim();
    if (!content) return;
    const ids = this.readIds();
    if (!ids) return;

    this.text.value = "";
    this.fitTextBox();
    this.setStatus("");
    this.addBubble("user", content);

    await this.stream(
      "/messages/send/message/stream",
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ conversation_id: ids.conversationId, customer_id: ids.customerId, content }),
      },
      null,
    );
  }

  async toggleRecording() {
    if (this.recorder.isRecording) {
      this.recorder.stop();
      return;
    }
    if (this.busy || !this.readIds()) return;

    try {
      await this.recorder.start();
      this.micButton.setAttribute("aria-pressed", "true");
      this.micButton.setAttribute("aria-label", "Stop recording");
      this.sendButton.disabled = true;
      this.text.disabled = true;
      this.presence.recording();
      this.setStatus(`Recording. Press the mic again to send (up to ${MAX_RECORDING_SECONDS} s).`);
    } catch (error) {
      this.setStatus(`Microphone is not available: ${error.message}`, true);
    }
  }

  showRecordingProgress(progress, secondsLeft) {
    this.micButton.style.setProperty("--progress", progress);
    this.setStatus(`Recording, ${Math.ceil(secondsLeft)} s left. Press the mic again to send.`);
  }

  resetMic() {
    this.micButton.setAttribute("aria-pressed", "false");
    this.micButton.setAttribute("aria-label", "Start recording");
    this.micButton.style.setProperty("--progress", 0);
  }

  async sendVoice(blob) {
    this.resetMic();
    this.setStatus("");
    const ids = this.readIds();
    if (!ids) {
      this.presence.ready();
      this.setBusy(false);
      return;
    }

    const userBubble = this.addBubble("user voice", "Transcribing your voice…", true);
    this.setBusy(true);

    let wav;
    try {
      wav = await WavEncoder.fromBlob(blob);
    } catch (error) {
      this.showError(userBubble, `Could not read the recording: ${error.message}`);
      this.setBusy(false);
      return;
    }

    const form = new FormData();
    form.append("audio", wav, "voice.wav");
    const query = new URLSearchParams({ conversation_id: ids.conversationId, customer_id: ids.customerId });

    await this.stream(`/messages/send/voice/stream?${query}`, { method: "POST", body: form }, userBubble);
  }

  async stream(url, options, userBubble) {
    this.setBusy(true);
    if (userBubble) this.presence.transcribing();
    else this.presence.cooking();
    const assistantBubble = this.addTypingBubble();
    let finished = false;

    try {
      const response = await fetch(url, options);
      if (!response.ok) {
        const detail = await ChatApp.readErrorDetail(response);
        if (userBubble) {
          assistantBubble.remove();
          this.showError(userBubble, detail);
        } else {
          this.showError(assistantBubble, detail);
        }
        finished = true;
        return;
      }

      await SseReader.read(response, (event, data) => {
        if (event === "transcription" && userBubble) {
          userBubble.className = "bubble user voice";
          userBubble.textContent = data.content;
          this.presence.cooking();
        } else if (event === "agent") {
          this.useAgentName(data.name);
        } else if (event === "tool") {
          this.presence.usingTool(data.name);
        } else if (event === "token") {
          this.writeToken(assistantBubble, data.content);
        } else if (event === "done") {
          this.finishAnswer(assistantBubble, data.content);
          finished = true;
        } else if (event === "error") {
          this.showError(assistantBubble, data.detail);
          finished = true;
        }
      });

      if (!finished) {
        this.showError(assistantBubble, "The connection closed before the answer was finished. Send the message again.");
      }
    } catch (error) {
      this.showError(assistantBubble, `Connection failed: ${error.message}`);
    } finally {
      this.setBusy(false);
      this.text.focus();
    }
  }

  static async getJson(url) {
    const response = await fetch(url);
    if (!response.ok) throw new Error(`Request failed with status ${response.status}`);
    return response.json();
  }

  static async readErrorDetail(response) {
    try {
      const body = await response.json();
      if (typeof body.detail === "string") return body.detail;
      if (Array.isArray(body.detail)) return body.detail.map((item) => item.msg).join("; ");
    } catch (error) {
      return `Request failed with status ${response.status}`;
    }
    return `Request failed with status ${response.status}`;
  }
}

new ChatApp().start();

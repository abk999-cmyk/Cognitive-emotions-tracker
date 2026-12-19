// AudioWorklet: collects 2048-sample frames on the audio thread (not throttled in
// background tabs) and posts them to the page, where level and pitch are computed.
// Nothing is recorded: each frame is analysed and discarded.
const FRAME = 2048;

class MicFrames extends AudioWorkletProcessor {
  constructor() {
    super();
    this.buf = new Float32Array(FRAME);
    this.n = 0;
  }

  process(inputs) {
    const ch = inputs[0] && inputs[0][0];
    if (ch) {
      let i = 0;
      while (i < ch.length) {
        const take = Math.min(ch.length - i, FRAME - this.n);
        this.buf.set(ch.subarray(i, i + take), this.n);
        this.n += take;
        i += take;
        if (this.n === FRAME) {
          this.port.postMessage(this.buf, [this.buf.buffer]);
          this.buf = new Float32Array(FRAME);
          this.n = 0;
        }
      }
    }
    return true;
  }
}

registerProcessor("mic-frames", MicFrames);

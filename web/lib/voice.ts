export const voiceSeconds = 30;

export function wav(chunks: Float32Array[], rate: number): Uint8Array<ArrayBuffer> {
  const size = 2 * chunks.reduce((sum, chunk) => sum + chunk.length, 0);
  const output = new Uint8Array(44 + size);
  const header = new DataView(output.buffer);
  for (const [offset, value] of [[0, "RIFF"], [8, "WAVEfmt "], [36, "data"]] as const)
    output.set(new TextEncoder().encode(value), offset);
  header.setUint32(4, size + 36, true);
  header.setUint32(16, 16, true);
  header.setUint16(20, 1, true);
  header.setUint16(22, 1, true);
  header.setUint32(24, rate, true);
  header.setUint32(28, rate * 2, true);
  header.setUint16(32, 2, true);
  header.setUint16(34, 16, true);
  header.setUint32(40, size, true);
  let offset = 44;
  for (const chunk of chunks)
    for (const sample of chunk) {
      const clipped = Math.min(1, Math.max(-1, sample));
      header.setInt16(offset, clipped * (clipped < 0 ? 32768 : 32767), true);
      offset += 2;
    }
  return output;
}

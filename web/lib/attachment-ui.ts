import type { Attachment, AttachmentLimits } from "./api";

export function attachmentLimitText(limits: AttachmentLimits) {
  const size = (bytes: number) => bytes % 1048576 === 0 ? `${bytes / 1048576} MiB`
    : `${new Intl.NumberFormat().format(bytes)} bytes`;
  return `Up to ${limits.attachment_files_per_message} files per message. ${size(limits.attachment_file_bytes)} per image or PDF, ${size(limits.attachment_text_bytes)} per text file.`;
}

export function validateFiles(files: File[], count: number, limits: AttachmentLimits) {
  if (count + files.length > limits.attachment_files_per_message) return "Too many files.";
  const cap = Math.max(limits.attachment_file_bytes, limits.attachment_text_bytes);
  const oversized = files.find((file) => file.size > cap);
  return oversized ? `${oversized.name} exceeds the file size limit.` : undefined;
}

export function canPreview(file: Attachment) {
  return file.kind === "image" && ["image/png", "image/jpeg", "image/webp", "image/gif"].includes(file.mime);
}

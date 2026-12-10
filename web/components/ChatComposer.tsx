"use client";

import { useLocale } from "@/lib/i18n";
import type { FormEvent, RefObject } from "react";
import { AttachmentControls, type useChatAttachments } from "./ChatAttachments";
import VoiceRecorder from "./VoiceRecorder";
import ChatModelPicker from "./ChatModelPicker";
import { IconArrowUp } from "./Icons";

type Props = {
  sid: string | null;
  attachments: ReturnType<typeof useChatAttachments>;
  attachmentsDisabled: boolean;
  sendingLock: RefObject<boolean>;
  box: RefObject<HTMLTextAreaElement | null>;
  busy: boolean;
  empty: boolean;
  role: string;
  speechToText?: boolean;
  text: string;
  setText: (text: string) => void;
  send: (event?: FormEvent) => Promise<void>;
  coding: boolean;
  codeMode: boolean;
  profile: string;
  options: { id: string; label: string; vision?: boolean }[];
  selectProfile: (profile: string) => void;
  selectMode: (code: boolean) => void;
};

export default function ChatComposer({
  sid, attachments, attachmentsDisabled, sendingLock, box, busy, empty, role,
  text, setText, send, speechToText, coding, codeMode, profile, options, selectProfile, selectMode,
}: Props) {
  const { t } = useLocale();
  return (
    <form className="composer" onSubmit={send}
      onDragOver={(event) => {
        if (event.dataTransfer.types.includes("Files")) event.preventDefault();
      }}
      onDrop={(event) => {
        if (!event.dataTransfer.files.length) return;
        event.preventDefault();
        if (!attachmentsDisabled && !sendingLock.current) void attachments.add(Array.from(event.dataTransfer.files));
      }}
      onPaste={(event) => {
        if (!event.clipboardData.files.length) return;
        event.preventDefault();
        if (!attachmentsDisabled && !sendingLock.current) void attachments.add(Array.from(event.clipboardData.files));
      }}>
      <AttachmentControls sid={sid} attachments={attachments} disabled={attachmentsDisabled} />
      {attachments.error && <p className="error" role="alert">{attachments.error} {attachments.hint}</p>}
      <textarea
        ref={box}
        aria-label={t.composer}
        value={text}
        rows={1}
        placeholder={empty ? t.placeholder : t.reply}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault();
            send();
          }
        }}
      />
      {speechToText && <VoiceRecorder key={sid ?? "draft"} disabled={busy}
        onTranscript={(draft) => { setText([text, draft].filter(Boolean).join(" ")); box.current?.focus(); }} />}
      <div className="composer-bar">
        <span className="role-chip" title="What TosAI may do for you">
          {role === "viewer" ? "Read-only" : role === "operator" ? "Changes need approval" : "Admin · approvals on"}
        </span>
        <div className="composer-right">
          <ChatModelPicker coding={coding} codeMode={codeMode} profile={profile}
            options={options} onProfile={selectProfile}
            onMode={selectMode}
          />
          <button className="send" disabled={busy || attachments.progress !== undefined || (!text.trim() && !attachments.files.length) || !options.length} aria-label={t.send} title="Send (Enter)">
            <IconArrowUp size={16} />
          </button>
        </div>
      </div>
    </form>
  );
}

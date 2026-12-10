"""Incremental terminal control removal for text-only output."""


class TerminalText:
    def __init__(self):
        self.state = "text"

    def feed(self, chunk):
        safe = []
        for char in chunk:
            code = ord(char)
            if self.state == "text":
                if char == "\x1b":
                    self.state = "escape"
                elif char == "\x9b":
                    self.state = "csi"
                elif char in "\x90\x98\x9d\x9e\x9f":
                    self.state = "string"
                elif char in "\n\t" or (code >= 32 and not 127 <= code <= 159):
                    safe.append(char)
            elif self.state == "escape":
                if char == "[":
                    self.state = "csi"
                elif char in "]PX^_":
                    self.state = "string"
                elif 32 <= code <= 47:
                    self.state = "intermediate"
                elif char != "\x1b":
                    self.state = "text"
            elif self.state in {"csi", "intermediate"}:
                if char == "\x1b":
                    self.state = "escape"
                elif (self.state == "csi" and 64 <= code <= 126
                      or self.state == "intermediate" and 48 <= code <= 126):
                    self.state = "text"
            elif char in "\x07\x9c" or (self.state == "string_escape" and char == "\\"):
                self.state = "text"
            else:
                self.state = "string_escape" if char == "\x1b" else "string"
        return "".join(safe)

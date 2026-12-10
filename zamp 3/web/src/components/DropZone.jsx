import { useState } from "react";

// The dashed drop area. Click or keyboard opens the file picker; dropping a file works too.
// It only reports the chosen File upward through onFile.
// `dragging` forces the dragging look (used by the dev gallery).
export default function DropZone({ onFile, disabled = false, dragging = false }) {
  const [over, setOver] = useState(false);
  const isDragging = dragging || over;

  function stop(event) {
    event.preventDefault();
    event.stopPropagation();
  }

  function handleDrop(event) {
    stop(event);
    setOver(false);
    if (disabled) return;
    const file = event.dataTransfer && event.dataTransfer.files && event.dataTransfer.files[0];
    if (file && onFile) onFile(file);
  }

  function handleChange(event) {
    const file = event.target.files && event.target.files[0];
    event.target.value = "";
    if (file && onFile) onFile(file);
  }

  const classes = ["dropzone"];
  if (isDragging && !disabled) classes.push("dropzone--dragging");
  if (disabled) classes.push("dropzone--disabled");

  return (
    <label
      className={classes.join(" ")}
      onDragEnter={(e) => {
        stop(e);
        if (!disabled) setOver(true);
      }}
      onDragOver={(e) => {
        stop(e);
        if (!disabled) setOver(true);
      }}
      onDragLeave={(e) => {
        stop(e);
        setOver(false);
      }}
      onDrop={handleDrop}
    >
      <svg
        className="dropzone__icon"
        aria-hidden="true"
        width="40"
        height="40"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
        strokeLinejoin="round"
      >
        <path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z" />
        <path d="M14 3v5h5" />
        <path d="M12 17v-6" />
        <path d="M9.5 13.5 12 11l2.5 2.5" />
      </svg>
      <span className="dropzone__title">Drag your invoice PDF here</span>
      <span className="dropzone__or">or</span>
      <span className="dropzone__button">Choose a PDF</span>
      <span className="dropzone__hint">PDF with selectable text · up to 4 MB · one invoice per file</span>
      <input
        className="dropzone__input"
        type="file"
        accept="application/pdf"
        disabled={disabled}
        onChange={handleChange}
      />
    </label>
  );
}

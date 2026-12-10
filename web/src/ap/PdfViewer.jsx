import { useEffect, useRef, useState } from "react";
import workerUrl from "pdfjs-dist/build/pdf.worker.min.mjs?url";

// Draws the invoice PDF with PDF.js: one canvas per page with a selectable text layer on top.
// Only the review screen renders this. PDF.js itself is fetched the first time a PDF is drawn.
// Adapted from the reference viewer: the evidence highlighting is removed.
const MAX_WIDTH = 820;

// Shown when there is no PDF to draw or PDF.js could not draw it.
export function PdfNotice({ url }) {
  return (
    <div className="review-pdf-notice" role="status">
      <div className="review-pdf-notice__title">The PDF could not be drawn here</div>
      <div>The extracted fields are still shown beside it.</div>
      {url && (
        <a className="review-linkbutton" href={url} target="_blank" rel="noopener noreferrer">
          Open the PDF in a new tab
        </a>
      )}
    </div>
  );
}

export default function PdfViewer({ url }) {
  const hostRef = useRef(null);
  const [phase, setPhase] = useState(url ? "loading" : "failed");

  useEffect(() => {
    if (!url) {
      setPhase("failed");
      return undefined;
    }
    let cancelled = false;
    let loadingTask = null;
    const pending = [];
    setPhase("loading");

    async function draw() {
      const pdfjs = await import("pdfjs-dist");
      if (cancelled) return;
      pdfjs.GlobalWorkerOptions.workerSrc = workerUrl;
      const res = await fetch(url, { credentials: "omit", referrerPolicy: "no-referrer" });
      if (!res.ok) throw new Error("download failed");
      const bytes = new Uint8Array(await res.arrayBuffer());
      if (cancelled) return;
      // A carrier-supplied file: no eval, no XFA forms, and pages are drawn without annotations.
      loadingTask = pdfjs.getDocument({ data: bytes, isEvalSupported: false, enableXfa: false });
      const doc = await loadingTask.promise;
      if (cancelled) return;
      const host = hostRef.current;
      if (!host) return;
      host.replaceChildren();
      const width = Math.min(MAX_WIDTH, host.clientWidth || MAX_WIDTH);
      const ratio = window.devicePixelRatio || 1;

      for (let n = 1; n <= doc.numPages; n += 1) {
        const page = await doc.getPage(n);
        if (cancelled) return;
        const scale = width / page.getViewport({ scale: 1 }).width;
        const viewport = page.getViewport({ scale });

        const wrap = document.createElement("div");
        wrap.className = "review-page";
        wrap.style.width = `${viewport.width}px`;
        wrap.style.height = `${viewport.height}px`;
        wrap.style.setProperty("--total-scale-factor", String(scale));
        wrap.style.setProperty("--scale-round-x", "1px");
        wrap.style.setProperty("--scale-round-y", "1px");

        const canvas = document.createElement("canvas");
        canvas.width = Math.floor(viewport.width * ratio);
        canvas.height = Math.floor(viewport.height * ratio);
        canvas.style.width = `${viewport.width}px`;
        canvas.style.height = `${viewport.height}px`;
        wrap.append(canvas);

        const layer = document.createElement("div");
        layer.className = "review-textlayer";
        wrap.append(layer);
        host.append(wrap);

        const renderTask = page.render({
          canvas,
          viewport: page.getViewport({ scale: scale * ratio }),
          annotationMode: 0,
        });
        pending.push(renderTask);
        const textLayer = new pdfjs.TextLayer({
          textContentSource: page.streamTextContent(),
          container: layer,
          viewport,
        });
        pending.push(textLayer);
        await Promise.all([renderTask.promise, textLayer.render()]);
        if (cancelled) return;
      }
      setPhase("ready");
    }

    draw().catch(() => {
      if (cancelled) return;
      if (hostRef.current) hostRef.current.replaceChildren();
      setPhase("failed");
    });

    return () => {
      cancelled = true;
      for (const task of pending) {
        try {
          task.cancel();
        } catch {
          // already finished
        }
      }
      if (loadingTask) loadingTask.destroy().catch(() => {});
    };
  }, [url]);

  return (
    <div className="review-viewer">
      {phase === "loading" && <div className="review-pdf-loading">Loading the PDF…</div>}
      {phase === "failed" && <PdfNotice url={url} />}
      <div className="review-pages" ref={hostRef} hidden={phase === "failed"} />
    </div>
  );
}

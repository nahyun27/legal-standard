/** Word(.docx) 서면을 화면에 그대로 그리기 — docx-preview(머리글·로고·바닥글 쪽 번호·표 포함). 필요할 때만 불러온다. */
export async function renderDocx(blob: Blob, body: HTMLElement, styles: HTMLElement) {
  const { renderAsync } = await import('docx-preview');
  await renderAsync(blob, body, styles, { inWrapper: true, breakPages: true, ignoreLastRenderedPageBreak: true, renderHeaders: true, renderFooters: true, experimental: true });
}

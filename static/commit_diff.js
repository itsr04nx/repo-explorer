function cfSwitchTab(t) {
  document.getElementById('cfTab-diff').classList.toggle('active', t === 'diff');
  document.getElementById('cfTab-files').classList.toggle('active', t === 'files');
  document.getElementById('cfPane-diff').style.display = t === 'diff' ? '' : 'none';
  document.getElementById('cfPane-files').style.display = t === 'files' ? '' : 'none';
}
function cfJumpTo(anchor) {
  cfSwitchTab('diff');
  const box = document.getElementById(anchor);
  if (!box) return false;
  box.classList.remove('collapsed');
  box.scrollIntoView({ behavior: 'smooth', block: 'start' });
  document.querySelectorAll('.cf-item').forEach(el => el.classList.toggle('active', el.getAttribute('href') === '#' + anchor));
  return false;
}
function cfToggleBox(hdr) {
  const box = hdr.closest('.cf-diff-box');
  if (box) box.classList.toggle('collapsed');
}
function cfToggleAll(collapse) {
  document.querySelectorAll('.cf-diff-box').forEach(b => b.classList.toggle('collapsed', Boolean(collapse)));
}
function cfFilterFiles(q) {
  const qq = String(q || '').trim().toLowerCase();
  document.querySelectorAll('.cf-item, .cf-diff-box, #cfSummaryBody tr').forEach(el => {
    const fn = el.getAttribute('data-fname') || '';
    el.style.display = (!qq || fn.includes(qq)) ? '' : 'none';
  });
}

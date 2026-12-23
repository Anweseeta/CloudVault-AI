const theme = document.querySelector('#theme');
if (localStorage.getItem('cloudvault-theme') === 'light') document.documentElement.classList.add('light');
theme?.addEventListener('click', () => {
  document.documentElement.classList.toggle('light');
  localStorage.setItem('cloudvault-theme', document.documentElement.classList.contains('light') ? 'light' : 'dark');
});
const drop = document.querySelector('.drop');
const input = drop?.querySelector('input');
drop?.addEventListener('dragover', e => { e.preventDefault(); drop.classList.add('dragging'); });
drop?.addEventListener('dragleave', () => drop.classList.remove('dragging'));
drop?.addEventListener('drop', e => { e.preventDefault(); drop.classList.remove('dragging'); input.files = e.dataTransfer.files; });

const selectDocuments = document.querySelector('[data-select-documents]');
if (selectDocuments) {
  const checkboxes = [...selectDocuments.form.querySelectorAll('input[name="ids"]')];
  const updateLabel = () => {
    selectDocuments.textContent = checkboxes.every(box => box.checked) ? 'Clear selection' : 'Select all';
  };
  selectDocuments.addEventListener('click', () => {
    const selectAll = checkboxes.some(box => !box.checked);
    checkboxes.forEach(box => { box.checked = selectAll; });
    updateLabel();
  });
  checkboxes.forEach(box => box.addEventListener('change', updateLabel));
  updateLabel();
}

(() => {
  // Keep the original in this document only. Never render mail HTML or a PDF as active content.
  function objectURL(encoded, type) {
    const bytes = Uint8Array.from(atob(encoded), c => c.charCodeAt(0));
    return URL.createObjectURL(new Blob([bytes], {type}));
  }

  function fileRow(file) {
    const row = document.querySelector('#mailbox-file').content.firstElementChild.cloneNode(true);
    const link = row.querySelector('a');
    const details = row.querySelector('details');
    const meta = row.querySelector('.muted');
    if (file.filename) {
      row.querySelector('bdi').textContent = file.filename;
      meta.textContent = file.type + ' · ' + file.size + ' ' + meta.dataset.unit;
    } else {
      meta.parentElement.remove();
    }
    if (file.status !== 'available') {
      link.remove();
      details.remove();
      return row;
    }
    row.querySelector('[data-unavailable]').remove();
    const image = file.type.startsWith('image/');
    link.href = objectURL(file.content, image ? file.type : 'application/octet-stream');
    link.download = file.filename;
    link.querySelector('span').textContent = ' ' + file.filename;
    if (image || file.preview) {
      const summary = details.querySelector('summary');
      summary.textContent = image ? summary.dataset.image : summary.dataset.pdf;
      summary.append(link.querySelector('span').cloneNode(true));
      const img = details.querySelector('img');
      img.alt = file.filename;
      img.src = image ? link.href : objectURL(file.preview, 'image/png');
    } else {
      details.remove();
    }
    return row;
  }

  for (const button of document.querySelectorAll('button[data-mailbox-url]')) {
    button.addEventListener('click', async () => {
      const status = button.previousElementSibling;
      const labels = button.dataset;
      button.disabled = true;
      status.textContent = labels.loading;
      try {
        const response = await fetch(labels.mailboxUrl, {
          method: 'POST', mode: 'same-origin', redirect: 'error', cache: 'no-store',
          headers: {'X-Requested-With': 'XMLHttpRequest'}
        });
        if (response.status === 404) {
          status.textContent = labels.unverified;
        } else if (response.ok) {
          const {files} = await response.json();
          button.closest('li').after(...files.map(fileRow));
          status.textContent = files.length ? labels.found : labels.empty;
          button.remove();
        } else {
          status.textContent = labels.failed;
        }
      } catch {
        status.textContent = labels.failed;
      } finally {
        button.disabled = false;
        status.focus({preventScroll: true});
      }
    });
  }
})();

/*jshint esversion: 6 */
document.addEventListener('DOMContentLoaded', function () {
    var modalEl = document.getElementById('pageInfoModal');
    if (!modalEl) {
        return;
    }

    var storageKey = modalEl.dataset.storageKey;
    var checkbox = document.getElementById('pageInfoDontShowAgain');
    var reopenBtn = document.getElementById('pageInfoIcon');
    var okBtn = document.getElementById('pageInfoOkBtn');
    var closeBtn = document.getElementById('pageInfoCloseBtn');

    function showModal() {
        modalEl.style.display = 'flex';
    }

    function hideModal() {
        modalEl.style.display = 'none';
        if (checkbox.checked) {
            localStorage.setItem(storageKey, 'true');
        } else {
            localStorage.clear(storageKey);
        }
    }

    if (localStorage.getItem(storageKey) !== 'true') {
        showModal();
    }

    if (reopenBtn) {
        reopenBtn.addEventListener('click', showModal);
    }
    okBtn.addEventListener('click', hideModal);
    closeBtn.addEventListener('click', hideModal);
    modalEl.addEventListener('click', function (event) {
        if (event.target === modalEl) {
            hideModal();
        }
    });
});

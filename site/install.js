const packages = {
  debian: 'sudo apt install python3-gi gir1.2-gtk-4.0 python3-yaml curl wine',
  fedora: 'sudo dnf install python3-gobject gtk4 python3-pyyaml curl wine',
  arch: 'sudo pacman -S python-gobject gtk4 python-yaml curl wine',
};

const distro = document.querySelector('#distro');
const dependencies = document.querySelector('#dependencies');
const status = document.querySelector('#copy-status');
distro.addEventListener('change', () => {
  dependencies.textContent = packages[distro.value];
  status.textContent = '';
});

if (navigator.clipboard) {
  for (const button of document.querySelectorAll('button[data-copy]')) {
    button.hidden = false;
    button.addEventListener('click', async () => {
      try {
        const command = document.getElementById(button.dataset.copy).textContent;
        await navigator.clipboard.writeText(command);
        status.textContent = 'Command copied.';
      } catch {
        status.textContent = 'Select and copy the command manually.';
      }
    });
  }
}

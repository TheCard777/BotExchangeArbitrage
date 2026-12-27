#!/usr/bin/env bash
set -e
trap 'echo ""; read -p "Appuie sur Entree pour fermer cette fenetre..." _' EXIT

cd "$(dirname "$0")"

# Guard against the most common mistake: running install.sh from INSIDE the
# zip/rar archive (WinRAR extracts just this one file to a temp folder). If the
# bot's files aren't next to this script, tell the user to extract first.
if [ ! -f requirements.txt ] || [ ! -f setup_wizard.py ]; then
  echo "======================================================================"
  echo "  Il manque des fichiers du bot dans ce dossier."
  echo ""
  echo "  Tu as probablement lance install.sh SANS decompresser l'archive."
  echo ""
  echo "  -> Clic droit sur le fichier .zip / .rar recu -> \"Extraire tout\""
  echo "     (Extract all). Ouvre le dossier extrait, PUIS lance install.sh"
  echo "     depuis CE dossier-la."
  echo "======================================================================"
  exit 1
fi

PYTHON_BIN=""
for candidate in python3 python; do
  if command -v "$candidate" >/dev/null 2>&1; then
    PYTHON_BIN="$candidate"
    break
  fi
done

if [ -z "$PYTHON_BIN" ]; then
  echo "Python 3 n'est pas installe. Installe-le avant de continuer (python.org)."
  exit 1
fi

if [ ! -d .venv ]; then
  echo "Creation de l'environnement Python..."
  "$PYTHON_BIN" -m venv .venv
fi

if [ -f .venv/bin/python ]; then
  VENV_PYTHON=.venv/bin/python
elif [ -f .venv/Scripts/python.exe ]; then
  VENV_PYTHON=.venv/Scripts/python.exe
else
  echo "Erreur : environnement Python introuvable apres sa creation."
  exit 1
fi

echo "Installation des dependances..."
# Always go through "python -m pip": on Windows, pip.exe cannot replace itself
# and the upgrade fails with "To modify pip, please run the following command".
# Upgrading pip is only a nice-to-have, so a failure here must not stop the install.
INSTALLED=0
# The full zip ships every library for Windows (Python 3.10 to 3.14) in
# wheels/: install from there first, without internet, so a weak or filtered
# connection can't break the install. Anything missing -> normal download.
if [ -d wheels ] && ls wheels/*.whl >/dev/null 2>&1; then
  echo "Installation depuis les fichiers inclus (sans internet)..."
  "$VENV_PYTHON" -m pip install --no-index --find-links wheels --upgrade pip -q >/dev/null 2>&1 || true
  if "$VENV_PYTHON" -m pip install --no-index --find-links wheels -r requirements.txt -q; then
    INSTALLED=1
    echo "Dependances installees depuis le zip."
  else
    echo "(fichiers inclus incomplets pour ce Python, telechargement normal...)"
  fi
fi
if [ "$INSTALLED" = "0" ]; then
  "$VENV_PYTHON" -m pip install --upgrade pip -q || echo "(mise a jour de pip ignoree, on continue)"
  if ! "$VENV_PYTHON" -m pip install -r requirements.txt -q; then
    echo ""
    echo "Erreur pendant l'installation des dependances (voir le message ci-dessus)."
    echo "Verifie ta connexion internet puis relance ./install.sh"
    exit 1
  fi
fi

echo ""
# In Git Bash (mintty) getpass can't hide the API-key input; winpty gives a
# real console so the key stays masked. Fall back to a plain run otherwise.
if [ -n "$MSYSTEM" ] && command -v winpty >/dev/null 2>&1; then
  winpty "$VENV_PYTHON" setup_wizard.py
else
  "$VENV_PYTHON" setup_wizard.py
fi

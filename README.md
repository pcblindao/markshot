# Markshot

Captura de região para Linux (GNOME/Wayland) e Windows. Fica em segundo plano:
**Print Screen** seleciona uma região, copia para a área de transferência e salva em
`~/Imagens/Screenshots`. **Ctrl+Print** abre a captura com editor.

## Estrutura

| Caminho | O que é |
|---|---|
| `markshot.py` | Todo o app (PySide6) |
| `assets/` | Logos e ícones |
| `packaging/build_deb.sh` | Gera o `.deb` para Linux |
| `packaging/build_windows.ps1`, `markshot.iss` | Gera o instalador do Windows |
| `.github/workflows/build.yml` | Build automático no GitHub |
| `dist/` | Instaladores gerados (fora do git) |

## Gerar e instalar no Linux

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
bash packaging/build_deb.sh 1.0.1
deactivate
sudo dpkg -i dist/markshot_1.0.1_amd64.deb
markshot --quit; markshot &                          # reinicia o app
```

## Comandos

- `markshot` — inicia em segundo plano
- `markshot --capture` / `--capture --edit` — captura (usado pelos atalhos)
- `markshot --settings` — configurações
- `markshot --quit` — encerra
- `markshot --selftest` — captura automática de teste e sai

## Notas

- **1.0.1:** no GNOME/Wayland a captura usa o xdg-desktop-portal. O GNOME só permite captura
  silenciosa para apps autorizados; sem isso ela era negada. O app agora se autoriza sozinho
  (`grant_screenshot_permission`).

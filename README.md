# Hub de Tally

Tally sem fio para **ATEM**, **vMix** e **OBS**: um programa no computador (o hub) e tallys com ESP8266 ou ESP32.

## Instalar no Windows

1. Baixe `HubDeTally-Instalar.exe` da [versão mais nova](../../releases/latest) e execute. O arquivo não tem assinatura
   digital: se o Windows avisar, clique em "Mais informações" e "Executar assim mesmo".
2. Abra o **Hub de Tally**, clique em **Abrir configuração** e escolha ATEM, vMix, OBS ou Simulador.
3. Ligue os tallys. Eles acham o hub sozinhos. Se o computador tiver mais de uma rede, escolha em
   **Rede dos tallys** a mesma do Wi-Fi deles.

Quando sai uma versão nova, a janela do hub mostra o botão **Atualizar**. Nada é instalado sem você clicar.

O hub e os tallys conversam sem senha: use em uma rede sua.

## Código

- `hub/`: o hub (Python, só a biblioteca padrão) e o instalador
- `firmware/`: o programa do tally (PlatformIO)

## Licença e créditos

GPL-3.0, ver [LICENSE](LICENSE). Baseado em
[ATEM_tally_light_with_ESP8266](https://github.com/AronHetLam/ATEM_tally_light_with_ESP8266) (AronHetLam) e nas
bibliotecas ATEM da [SKAARHOJ](https://www.skaarhoj.com/).

# Hub de Tally

Tally sem fio para **ATEM**, **vMix** e **OBS**: um programa no computador (o hub) e tallys com ESP8266 ou ESP32.

## Instalar no Windows

1. Baixe `HubDeTally-Instalar-<versão>.exe` da [versão mais nova](../../releases/latest) e execute. O arquivo não tem assinatura
   digital: se o Windows avisar, clique em "Mais informações" e "Executar assim mesmo".
2. Abra o **Hub de Tally**, clique em **Abrir configuração** e escolha ATEM, vMix, OBS ou Simulador.
3. Ligue os tallys. Eles acham o hub sozinhos. Se o computador tiver mais de uma rede, escolha em
   **Rede dos tallys** a mesma do Wi-Fi deles.

Minimizado, o hub fica ao lado do relógio (no Windows 11, às vezes dentro da setinha `^`).

Quando sai uma versão nova, a janela do hub mostra o botão **Atualizar**. Nada é instalado sem você clicar.

**Tallys:** o hub leva junto o programa deles. Na página de configuração, em **Tallys conectados**, aparece o botão
**Atualizar**. O hub confere a placa, o espaço, o sinal do Wi-Fi e se a câmera está no programa ou no preview, atualiza
um de cada vez e para se algum não voltar. Um tally com programa antigo precisa ser gravado uma vez pelo cabo USB.

O hub e os tallys conversam sem senha: use em uma rede sua.

## Código

- `hub/`: o hub (Python, só a biblioteca padrão) e o instalador
- `firmware/`: o programa do tally (PlatformIO)

## Licença e créditos

GPL-3.0, ver [LICENSE](LICENSE). Baseado em
[ATEM_tally_light_with_ESP8266](https://github.com/AronHetLam/ATEM_tally_light_with_ESP8266) (AronHetLam) e nas
bibliotecas ATEM da [SKAARHOJ](https://www.skaarhoj.com/).

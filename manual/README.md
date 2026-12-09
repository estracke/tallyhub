# Manual do Hub de Tally

O **hub** é um programa no computador (Windows). Ele lê o **ATEM**, o **vMix** ou o **OBS** e avisa os **tallys**
pela rede. Cada tally é uma plaquinha com luz, presa na câmera.

Esquemas de solda: **[Ligações das luzes](LIGACOES.md)**.

- [1. Instalar o hub](#1-instalar-o-hub)
- [2. Dizer de onde vem o tally](#2-dizer-de-onde-vem-o-tally)
- [3. Gravar uma placa nova](#3-gravar-uma-placa-nova)
- [4. Configurar o tally](#4-configurar-o-tally)
- [5. Luzes: modos, brilho e cores](#5-luzes-modos-brilho-e-cores)
- [6. No dia a dia](#6-no-dia-a-dia)
- [7. Atualizar](#7-atualizar)
- [8. Problemas comuns](#8-problemas-comuns)

## 1. Instalar o hub

1. Baixe `HubDeTally-Instalar-<versão>.exe` na
   [versão mais nova](https://github.com/estracke/tallyhub/releases/latest) e execute.
2. O arquivo não tem assinatura digital. Se o Windows avisar, clique em **Mais informações** e **Executar assim mesmo**.
3. Abra o **Hub de Tally** e clique em **Abrir configuração**.

O computador do hub precisa estar na **mesma rede** do Wi-Fi dos tallys. Pode ser o computador do OBS ou do vMix.

A página de configuração também abre no celular, na mesma rede: `http://IP-DO-COMPUTADOR:8080`.

## 2. Dizer de onde vem o tally

Na página, em **De onde vem o tally**, escolha uma opção, preencha e toque em **Salvar**.

| Opção | O que preencher |
|---|---|
| **ATEM** | IP da mesa, o mesmo do ATEM Software Control. |
| **vMix** | IP do computador do vMix. No mesmo computador, `127.0.0.1`. |
| **OBS** | IP, porta e senha do WebSocket. No mesmo computador, `127.0.0.1`. |
| **Simulador** | Nada. Serve para testar sem equipamento. |

**No OBS:** Ferramentas → Configurações do servidor WebSocket → ative e use **Mostrar informações de conexão**.
O verde (preview) só aparece com o **Modo Estúdio** ligado.

**Câmeras:** diga quantas são (1 a 20). Se a câmera 1 não for a entrada 1 da mesa, escreva o número certo ao lado
dela (no OBS, escolha a cena).

**Rede dos tallys:** só mexa se o computador tiver mais de uma rede. Escolha a mesma do Wi-Fi dos tallys.

Quando o quadro do topo fica **verde** (“funcionando”), o hub está lendo a fonte.

## 3. Gravar uma placa nova

Só na primeira vez. Depois disso o hub atualiza o tally pelo Wi-Fi.

**Pelo navegador** (Mac ou Windows, sem instalar nada):

1. Baixe o arquivo da sua placa:
   - [D1 mini](https://github.com/estracke/tallyhub/releases/latest/download/tally-d1-mini.bin)
   - [ESP32-C3 SuperMini](https://github.com/estracke/tallyhub/releases/latest/download/tally-esp32c3-supermini.bin)
   - [ESP32 DevKit](https://github.com/estracke/tallyhub/releases/latest/download/tally-esp32.bin)
2. Ligue a placa no computador com um **cabo USB de dados** (muitos cabos só carregam).
3. No **Chrome** ou **Edge**, abra <https://espressif.github.io/esptool-js/>.
4. Em **Program**, clique em **Connect** e escolha a porta da placa.
5. Em **Flash Address**, troque `0x1000` por **`0x0`**.
6. Escolha o arquivo, clique em **Program** e espere terminar.
7. Tire o cabo e ligue de novo.

Se não conectar na ESP32-C3, segure o botão **BOOT** enquanto liga o cabo.

**Pelo PlatformIO** (para quem mexe no código), com o ambiente da placa (`d1_mini`, `esp32c3_supermini` ou
`esp32dev`):

```
pio run -d firmware -e d1_mini -t upload
```

## 4. Configurar o tally

1. Ligue o tally. Sem rede configurada, ele cria um Wi-Fi chamado **Tally-XXXX**, sem senha.
2. Entre nessa rede pelo celular. Se ele avisar que não há internet, mande continuar conectado.
3. Abra **192.168.4.1**.
4. Preencha:
   - **Número da câmera**
   - **Apelido** (opcional, ajuda a achar o tally no hub)
   - **Nome da rede** e **Senha do Wi-Fi** (só redes de **2,4 GHz**)
5. Toque em **Salvar e reiniciar**.

Ele acha o hub sozinho e aparece em **Tallys conectados**.

Para mexer depois: na página do hub, toque em **abrir** ao lado do tally (o celular precisa estar na mesma rede).

**Mudou de lugar ou de Wi-Fi?** Depois de uns 20 segundos sem achar a rede salva, o tally volta a criar o
**Tally-XXXX**.

## 5. Luzes: modos, brilho e cores

O tally tem até duas luzes. Em **Luzes**, escolha o que cada uma faz:

| Modo | Para quê |
|---|---|
| **Vermelho no ar, verde no preview** | a luz de quem opera a câmera |
| **Verde sempre aceso, vermelho no ar** | igual, mas fica verde quando a câmera está livre |
| **Só vermelho (frente, sem avisos)** | a luz virada para quem aparece na câmera |
| **Transmissão On Air (sem avisos)** | vermelha enquanto a transmissão está no ar |

**Brilho:** um controle de 1% a 100% para cada luz. Ao soltar, as duas acendem em vermelho por 5 segundos para
comparar. Vale de verdade depois de salvar. Perto de 100% quase não se nota diferença; para suavizar, tente 30% ou menos.

**Testar as luzes:** pisca uma de cada vez, para saber qual é qual.

### O que as cores significam

| Cor | Significado |
|---|---|
| **Vermelho** | no ar (programa) |
| **Verde** | próxima (preview) |
| **Apagado** | câmera livre |
| **Branco fixo** | configuração ou atualização |
| **Azul piscando** | sem Wi-Fi |
| **Rosa piscando** | não achou o hub |
| **Amarelo piscando** | o hub parou de enviar |

As cores de aviso precisam do **fio azul** ligado. Num LED só vermelho e verde, o rosa aparece como **vermelho
piscando**: não é “no ar”.

## 6. No dia a dia

1. Ligue o computador e abra o **Hub de Tally** (ele pode abrir junto com o Windows).
2. Ligue os tallys.
3. Confira o quadro verde e o número de **Tallys conectados**.

**Minimizar** guarda o hub ao lado do relógio, ainda funcionando (no Windows 11, às vezes dentro da setinha `^`).
**Fechar** desliga: os tallys passam a piscar.

Os tallys funcionam sem internet. Só a busca por versões novas do hub precisa dela.

## 7. Atualizar

**O hub:** quando sai versão nova, a janela mostra **Atualizar para …**. Nada é instalado sem você clicar. A
configuração continua.

**Os tallys:** o programa deles vem dentro do hub, então atualize o hub primeiro. Depois, na página, em
**Tallys conectados**, use **Atualizar** em cada um ou **Atualizar todos os tallys**.

- O tally fica uns 20 segundos apagado.
- Se a câmera estiver no ar ou no preview, o hub avisa e pede confirmação.
- Atualize um e confira antes de atualizar todos. Evite fazer isso em cima da hora.
- Câmera, Wi-Fi e brilho continuam salvos.

## 8. Problemas comuns

| O que acontece | O que fazer |
|---|---|
| A rede **Tally-XXXX** não aparece | Ligue de novo sem apertar botões, espere 30 segundos e deixe o celular perto. |
| Tally com **azul piscando** | Confira nome e senha do Wi-Fi. A rede precisa ser de 2,4 GHz. |
| Tally com **rosa piscando** | O hub está aberto? Computador e tally na mesma rede? Escolha a rede certa em **Rede dos tallys**. |
| Tally com **amarelo piscando** | O hub perdeu a mesa ou o programa. Veja o quadro do topo da página. |
| Hub em amarelo, “sem sinal” | Confira o IP (e a senha do OBS). No ATEM, pode ser que as conexões da mesa estejam cheias. |
| Luz com a cor trocada | Fios trocados: veja as [ligações](LIGACOES.md). |
| A placa não liga com as luzes soldadas | Solte os fios e teste a placa sozinha. Depois religue um por um. |
| Hub: “não consegui verificar” atualização | Veja se o computador tem internet. Pode instalar a versão nova por cima, baixando pelo navegador. |

O hub e os tallys conversam **sem senha**: use numa rede sua. A senha do OBS fica salva no computador do hub, sem
criptografia. Para pedir ajuda, mande o arquivo `%APPDATA%\HubDeTally\hub.log`.

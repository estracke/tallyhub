# Ligações das luzes

[Voltar ao manual](README.md)

Use LEDs com o **comum no negativo** (cátodo comum). O comum vai no **G** (GND) da placa; cada cor vai no seu pino.

![Pernas do LED de três cores](img/led.svg)

- **Uma luz só?** Ligue apenas a **luz 1**.
- **LED só vermelho e verde?** Deixe o azul sem ligar.
- **Só vermelho na frente?** Basta o fio vermelho e o comum.

## Resistor

O recomendado é um resistor de **220 Ω** em cada perna de cor. Um só na perna comum também funciona, mas as cores
ficam mais fracas quando acendem juntas.

Ligar lâmpadas de 3 V direto no pino funciona na prática, mas **sem folga de segurança**: com o tempo pode
enfraquecer a lâmpada ou queimar o pino. Nesse caso, nunca ponha duas lâmpadas no mesmo pino.

## Energia

Alimente pelo **USB** (ou 5 V no pino **5V**). **Nunca** ligue 5 V no pino **3V3**.

## ESP32-C3 SuperMini

![Ligação na ESP32-C3 SuperMini](img/esp32c3-supermini.svg)

| | Vermelho | Verde | Azul | Comum |
|---|---|---|---|---|
| Luz 1 | **0** | **1** | **3** | **G** |
| Luz 2 | **4** | **5** | **6** | **G** |

- Deixe o pino **2** vazio e não deixe a solda encostar nele: pode impedir a placa de ligar.
- A luz vermelha da própria placa só indica energia.
- **Com uma luz da frente só vermelha**, dá para soldar tudo do mesmo lado: luz de trás em **0** e **1** (e **3**
  para o azul), vermelho da frente no **4**.

## Wemos D1 mini (ESP8266)

![Ligação na D1 mini](img/d1-mini.svg)

| | Vermelho | Verde | Azul | Comum |
|---|---|---|---|---|
| Luz 1 | **D0** | **D2** | **D1** | **G** |
| Luz 2 | **D4** | **D5** | **D6** | **G** |

## ESP32 DevKit

![Ligação na ESP32 DevKit](img/esp32-devkit.svg)

| | Vermelho | Verde | Azul | Comum |
|---|---|---|---|---|
| Luz 1 | **32** | **33** | **25** | **GND** |
| Luz 2 | **26** | **27** | **14** | **GND** |

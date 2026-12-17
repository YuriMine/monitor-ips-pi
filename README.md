# Monitor de IPs externos

Captura o tráfego de uma Raspberry Pi, separa os IPs de fora da rede local,
salva em **CSV** e envia o arquivo no **Telegram**, de hora em hora.

> Projeto Final 2 - Automação e Programabilidade em Redes (Prof. [Me. Wagner Loch](https://github.com/wagnerloch))
> Autor: **Yuri G.M** (Turma Noite)
> Apresentação: **27/11/2026**. Entrega: **04/12/2026 às 23:59**

## 1. Sobre o projeto e problema resolvido

É difícil saber com quais endereços da internet um equipamento está falando.
O script tira uma amostra de 60 segundos do tráfego a cada hora e lista os IPs
públicos encontrados (IPv4 e IPv6), com a quantidade de pacotes de cada um,
separando entrada e saída.

Limites: vê somente o tráfego da própria Raspberry (não o da rede toda) e
não registra o que passa fora da amostra. Os IPs do próprio Telegram podem
aparecer na lista.

## 2. Arquitetura e fluxo de funcionamento

```
cron (de hora em hora)
  -> tcpdump          captura os pacotes por 60 s (IPv4 e IPv6)
  -> filtro           mantém IPs públicos (descarta privados e multicast)
  -> CSV              grava ips_AAAA-MM-DD_HHhMMmSSs.csv
                      (ip, pacotes, entrada, saida)
  -> Telegram         envia o arquivo com resumo e top 3 IPs
  -> limpeza          apaga CSVs mais velhos que RETENCAO_DIAS
```

## 3. Tecnologias e APIs utilizadas

| Tecnologia | Uso |
|---|---|
| Python 3 | linguagem do projeto |
| tcpdump | captura de pacotes |
| `ipaddress` | separa IP público de privado |
| `requests` | envio HTTP |
| `python-dotenv` | leitura do arquivo `.env` |
| Telegram Bot API (`sendDocument`) | entrega do CSV |
| cron | agendamento |

## 4. Pré-requisitos e como executar

Pré-requisitos: Raspberry Pi OS (ou Debian), acesso `sudo`, Python 3.8 ou
superior e um bot do Telegram.

```bash
sudo apt update && sudo apt install -y git tcpdump python3-venv
git clone https://github.com/YuriMine/monitor-ips-pi.git
cd monitor-ips-pi
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env && chmod 600 .env
nano .env                          # preencha as 2 variáveis
sudo .venv/bin/python rede.py 30   # teste de 30 segundos
```

A interface padrão é `eth0`. No Wi-Fi, defina `INTERFACE=wlan0` no `.env`
(confira o nome com `ip -br a`) ou passe `--interface wlan0` no comando.
Outras opções no `.env`: `DURACAO_SEGUNDOS` (janela de captura, padrão 60)
e `RETENCAO_DIAS` (apaga CSVs antigos, padrão 30; `0` desliga a limpeza).
Para testar sem enviar ao Telegram: `sudo .venv/bin/python rede.py 30 --sem-telegram`.

Testes (sem sudo, sem tcpdump e sem rede):

```bash
.venv/bin/python -m unittest test_rede -v
```

Agendamento (`sudo crontab -e`):

```cron
PATH=/usr/sbin:/usr/bin:/sbin:/bin
0 * * * * /caminho/monitor-ips-pi/.venv/bin/python /caminho/monitor-ips-pi/rede.py >> /caminho/monitor-ips-pi/rede.log 2>&1
```

Os CSVs ficam na pasta do projeto e os mais velhos que `RETENCAO_DIAS`
(padrão: 30 dias) são apagados automaticamente a cada execução.

## 5. Demonstração (resultados)

Execução real em 26/11/2026 na Raspberry: com um `ping -c 10 8.8.8.8` durante
a janela de captura, o CSV gerado continha `8.8.8.8,20` e o arquivo chegou ao
Telegram. O endereço `200.160.7.196` (`e.st1.ntp.br`) também apareceu por causa
da sincronização de hora do sistema.

**Mensagem recebida no Telegram**, com o CSV anexado e a legenda com a quantidade
de IPs externos:

![Mensagem no Telegram](docs/telegram.png)

## 6. Melhorias futuras (roadmap)

1. Integrar ao secretaria-academica para validar a comunicação e devolver o IP de origem e o IP de destino.
2. Rodar sem root (capacidade `CAP_NET_RAW` + timer do systemd) em vez de cron do root.

## Estado atual

| Item | Estado |
|---|---|
| Captura, filtro, CSV e Telegram | validados na Raspberry em 26/11/2026 |
| Cron | ativo, de hora em hora, no crontab do root |
| Print do Telegram | incluído na seção 5 |
| IPv6, direção no CSV, limpeza de CSVs e testes | implementados; aguardando validação na Raspberry |

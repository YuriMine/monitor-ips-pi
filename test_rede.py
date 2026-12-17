# Testes do rede.py: rodam sem sudo, sem tcpdump e sem rede.
# Uso: python3 -m unittest test_rede -v

import os
import sys
import tempfile
import time
import types
import unittest
from collections import Counter, defaultdict

# Se requests/python-dotenv nao estiverem instalados, cria substitutos
# minimos so para o import do rede.py funcionar durante os testes.
try:
    import requests  # noqa: F401
except ImportError:
    requests = types.ModuleType("requests")
    requests.RequestException = type("RequestException", (Exception,), {})
    requests.ConnectionError = type("ConnectionError", (requests.RequestException,), {})
    requests.Timeout = type("Timeout", (requests.RequestException,), {})
    sys.modules["requests"] = requests
try:
    import dotenv  # noqa: F401
except ImportError:
    dotenv = types.ModuleType("dotenv")
    dotenv.load_dotenv = lambda *a, **k: None
    sys.modules["dotenv"] = dotenv

import rede


class TestAnalisarLinha(unittest.TestCase):
    def test_ipv4_com_portas(self):
        origem, destino = rede.analisar_linha(
            "12:00:00.123 IP 192.168.0.10.54321 > 8.8.8.8.53: UDP, length 29"
        )
        self.assertEqual(str(origem), "192.168.0.10")
        self.assertEqual(str(destino), "8.8.8.8")

    def test_ipv6_com_portas(self):
        origem, destino = rede.analisar_linha(
            "12:00:00.123 IP6 2800:3f0:4001::1.443 > fe80::1.12345: Flags [S]"
        )
        self.assertEqual(str(origem), "2800:3f0:4001::1")
        self.assertEqual(str(destino), "fe80::1")

    def test_linha_sem_ip_e_ignorada(self):
        self.assertIsNone(rede.analisar_linha("tcpdump: verbose output suppressed"))
        self.assertIsNone(rede.analisar_linha(""))


class TestFiltroEDirecao(unittest.TestCase):
    def test_so_ip_publico_conta_e_direcao_e_guardada(self):
        estatisticas = defaultdict(Counter)
        # saida: LAN -> 8.8.8.8 ; entrada: 8.8.8.8 -> LAN
        rede.registrar(estatisticas, *rede.analisar_linha(
            "IP 192.168.0.10.1111 > 8.8.8.8.53: UDP"))
        rede.registrar(estatisticas, *rede.analisar_linha(
            "IP 8.8.8.8.53 > 192.168.0.10.1111: UDP"))
        # privado, multicast e link-local nao entram
        rede.registrar(estatisticas, *rede.analisar_linha(
            "IP 192.168.0.10.5353 > 224.0.0.251.5353: UDP"))
        rede.registrar(estatisticas, *rede.analisar_linha(
            "IP6 fe80::1.1234 > ff02::fb.5353: UDP"))
        self.assertEqual(dict(estatisticas), {"8.8.8.8": Counter(entrada=1, saida=1)})


class TestCsvELimpeza(unittest.TestCase):
    def test_csv_tem_direcao_e_ordem(self):
        estatisticas = defaultdict(Counter)
        estatisticas["1.1.1.1"].update(entrada=2, saida=3)
        estatisticas["8.8.8.8"].update(saida=1)
        with tempfile.TemporaryDirectory() as pasta:
            arquivo = rede.escrever_csv(estatisticas, pasta=pasta)
            with open(arquivo) as f:
                linhas = f.read().strip().splitlines()
        self.assertEqual(linhas[0], "ip,pacotes,entrada,saida")
        self.assertEqual(linhas[1], "1.1.1.1,5,2,3")
        self.assertEqual(linhas[2], "8.8.8.8,1,0,1")

    def test_limpeza_apaga_so_os_antigos(self):
        with tempfile.TemporaryDirectory() as pasta:
            velho = os.path.join(pasta, "ips_2026-01-01_00h00m00s.csv")
            novo = os.path.join(pasta, "ips_2026-12-16_22h00m00s.csv")
            outro = os.path.join(pasta, "anotacoes.txt")
            for caminho in (velho, novo, outro):
                open(caminho, "w").close()
            antigo = time.time() - 40 * 24 * 60 * 60
            os.utime(velho, (antigo, antigo))
            os.utime(outro, (antigo, antigo))
            apagados = rede.limpar_csvs_antigos(30, pasta=pasta)
            self.assertEqual(apagados, 1)
            self.assertFalse(os.path.exists(velho))
            self.assertTrue(os.path.exists(novo))
            self.assertTrue(os.path.exists(outro))  # so mexe em ips_*.csv
            self.assertEqual(rede.limpar_csvs_antigos(0, pasta=pasta), 0)


class TestLegenda(unittest.TestCase):
    def test_legenda_resume_e_mostra_top(self):
        estatisticas = defaultdict(Counter)
        estatisticas["8.8.8.8"].update(entrada=10, saida=10)
        legenda = rede.montar_legenda(
            estatisticas, {"duracao": 60, "interface": "eth0"})
        self.assertIn("1 IPs externos, 20 pacotes em 60s (eth0)", legenda)
        self.assertIn("8.8.8.8 (20)", legenda)


if __name__ == "__main__":
    unittest.main()

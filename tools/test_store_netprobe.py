#!/usr/bin/env python3
"""Host regression for the exact numeric report, including partial runs."""
import unittest
from s21_net_report import report

def complete(dns=0, http=200, net=0, catalog=1):
    yield "S21NET1 start"
    for name in ("control", "store", "search"):
        yield f"S21NET1 target={name} dns={dns} v4={int(dns == 0)} v6=0 reach=2"
        yield f"S21NET1 target={name} http={http} net={net} bytes=100 catalog={catalog if name == 'search' else -1}"
    yield "S21NET1 end"

class ProbeReport(unittest.TestCase):
    def test_success_and_limit(self):
        result = report(complete())
        self.assertIn("DNS OK", result)
        self.assertIn("API pública retornou resultados", result)
        self.assertIn("não comprovam funcionamento", result)

    def test_dns_split(self):
        self.assertIn("HTTP respondeu apesar da falha DNS", report(complete(dns=8)))

    def test_tls_failure(self):
        result = report(complete(http=0, net=-1202, catalog=-1))
        self.assertIn("TLS/certificado", result)
        self.assertNotIn("API pública retornou resultados", result)

    def test_incomplete_and_restarted(self):
        rows = list(complete())
        self.assertIn("Coleta incompleta", report(rows[:3]))
        self.assertIn("Coleta incompleta", report(rows + rows[:2]))

    def test_not_a_catalog_response(self):
        for status, count, err in ((302,1,0),(200,0,0),(200,2,-10001)):
            self.assertNotIn("API pública retornou resultados", report(complete(http=status, catalog=count, net=err)))

    def test_no_raw_untrusted_data(self):
        rows = list(complete()) + ["S21NET1 PRIVATE https://private.invalid"]
        self.assertNotIn("PRIVATE", report(rows))
        self.assertIn("Coleta incompleta", report(["S21NET1 target=search http=200 net=0 bytes=10 catalog=1"]))

if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
# patch-hwid.py — s21xnu version.
# Adds SAP_HARDWARE_ID_{FILE,HEX} override to signer.rs. REQUIRED on s21xnu
# because the OneiOS default hardware_id belongs to a different device.
import os, pathlib, sys
DEFAULT = os.path.expanduser("~/s21-build/work/sapd/OneiOS-sapd")
src = os.environ.get("SAPD_SRC") or (sys.argv[1] if len(sys.argv) > 1 else DEFAULT)
p = pathlib.Path(src) / "tools/sapd/src/signer.rs"
text = p.read_text()
if "SAP_HARDWARE_ID_FILE" in text:
    print("signer.rs already patched"); sys.exit(0)
old = '''    pub fn oneios() -> Config {
        Config {
            setup_url: crate::SAP_SETUP_URL.to_string(),
            certificate_url: crate::SAP_CERTIFICATE_URL.to_string(),
            version: crate::SAP_VERSION,
            hardware_id: crate::SAP_HARDWARE_ID.to_vec(),
        }
    }'''
new = '''    pub fn oneios() -> Config {
        let mut hwid = crate::SAP_HARDWARE_ID.to_vec();
        let hex_src = std::env::var("SAP_HARDWARE_ID_FILE")
            .ok().and_then(|p| std::fs::read_to_string(p).ok())
            .or_else(|| std::env::var("SAP_HARDWARE_ID_HEX").ok());
        if let Some(raw) = hex_src {
            let t = raw.trim();
            if t.len() >= 2 && t.len() <= 40 && t.len() % 2 == 0 {
                let mut v = Vec::with_capacity(t.len() / 2);
                let mut ok = true;
                let b = t.as_bytes();
                for i in (0..b.len()).step_by(2) {
                    if let (Some(h), Some(l)) = ((b[i] as char).to_digit(16), (b[i+1] as char).to_digit(16)) {
                        v.push(((h << 4) | l) as u8);
                    } else { ok = false; break; }
                }
                if ok && !v.is_empty() && v.len() <= 20 {
                    eprintln!("sapd: using custom hardware_id ({} bytes)", v.len());
                    hwid = v;
                }
            }
        }
        Config {
            setup_url: crate::SAP_SETUP_URL.to_string(),
            certificate_url: crate::SAP_CERTIFICATE_URL.to_string(),
            version: crate::SAP_VERSION,
            hardware_id: hwid,
        }
    }'''
assert old in text, "signer.rs: target block not found"
p.write_text(text.replace(old, new, 1))
print(f"Patched {p}")

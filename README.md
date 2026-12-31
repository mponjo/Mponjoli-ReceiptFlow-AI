# Mponjoli ReceiptFlow AI

Mfumo unaosoma picha na PDF za risiti kwenye kompyuta yako (Windows), unakuacha uhakiki kila risiti, kisha unatoa ripoti ya PDF na Word. Hakuna API za kulipia, na hakuna risiti inayotumwa nje ya kompyuta.

- Risiti za manunuzi: muuzaji, namba ya risiti, tarehe, jumla, VAT, maelezo.
- Risiti za benki na simu za kutuma fedha: kiasi, lengo la muamala, mpokeaji, namba ya kumbukumbu (pamoja na QR code), tarehe, saa na hali ya muamala.
- Namba inajazwa pale tu usomaji unapokubaliana. Vinginevyo inaachwa wazi ili mtu aijaze.

**Kuanza:** pakua, fungua folda, bonyeza mara mbili `START.bat`. Maelezo kamili yapo kwenye [SOMA_KWANZA.md](SOMA_KWANZA.md).

**Majaribio**

    .venv\Scripts\python.exe tools\selftest.py
    .venv\Scripts\python.exe tools\selftest_transfer.py

    .venv\Scripts\python.exe tools\selftest_text.py

**Usahihi uliopimwa (Desemba 2026):** hati 55 za test ambazo hazikutumika kurekebisha, zilizotengenezwa kutoka risiti 5 halisi za benki moja kwa kuzungusha, kufifisha, kubana, kukata na kuscan: field 605 kati ya 605 sahihi. Majibu ya kulinganisha yalisomwa na AI, kisha yakathibitishwa na mwenye risiti. Usahihi kwa benki nyingine au risiti halisi za duka haujapimwa.

`tools/corpus.py` na `tools/evaluate.py` hupima usahihi wa kila field kwa risiti zako mwenyewe. Risiti hizo hukaa kwenye folda ya `testing/`, ambayo haipandishwi GitHub. Risiti zilizomo kwenye `sample_receipts/` ni za kubuni.

---
**English:** a local Windows app that reads receipt photos, PDFs and bank transfer slips with Tesseract OCR, has a person approve each one, and produces PDF and Word reports. Double-click `START.bat` to begin. All sample receipts in this repository are made up.

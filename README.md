# Mponjoli ReceiptFlow AI

Mfumo unaosoma picha na PDF za risiti kwenye kompyuta yako (Windows), unakuacha uhakiki kila risiti, kisha unatoa ripoti ya PDF na Word. Hakuna API za kulipia, na hakuna risiti inayotumwa nje ya kompyuta.

- Aina sita za hati: maduka, migahawa na hoteli, vituo vya mafuta, malipo ya simu na benki (Kiswahili), risiti za mkono, na ankara za A4. Aina inatambuliwa kutokana na maandishi ya hati, sio jina la faili.
- Risiti za manunuzi: muuzaji, namba ya risiti, tarehe, jumla, VAT, bidhaa moja moja. Mafuta: lita, bei ya lita, na hesabu inakaguliwa.
- Risiti za benki na simu za kutuma fedha: kiasi, lengo la muamala, mpokeaji, namba ya kumbukumbu (pamoja na QR code), tarehe, saa na hali ya muamala.
- Risiti za mkono: jina lililochapishwa linajazwa. Kilichoandikwa kwa mkono kinapendekezwa tu, na mtu anakihakiki.
- Tarehe, namba na kiasi vinasomwa mara ya pili na wasomaji wawili tofauti. Wasipokubaliana, sehemu inawekewa alama ya kutokuwa na uhakika.
- Namba inajazwa pale tu usomaji unapokubaliana. Vinginevyo inaachwa wazi ili mtu aijaze.
- Kila hati ina PDF yake yenye taarifa zote zilizosomwa. Sarafu isiyoandikwa kwenye hati haikisiwi.

**Kuanza:** pakua, fungua folda, bonyeza mara mbili `START.bat`. Maelezo kamili yapo kwenye [SOMA_KWANZA.md](SOMA_KWANZA.md).

**Majaribio**

    .venv\Scripts\python.exe tools\selftest.py
    .venv\Scripts\python.exe tools\selftest_transfer.py
    .venv\Scripts\python.exe tools\selftest_text.py
    .venv\Scripts\python.exe tools\selftest_tanzania.py
    .venv\Scripts\python.exe tools\selftest_long.py

**Usahihi uliopimwa (Desemba 2026):** hati 55 za test ambazo hazikutumika kurekebisha, zilizotengenezwa kutoka risiti 5 halisi za benki moja kwa kuzungusha, kufifisha, kubana, kukata na kuscan: field 605 kati ya 605 sahihi. Majibu ya kulinganisha yalisomwa na AI, kisha yakathibitishwa na mwenye risiti. Usahihi kwa benki nyingine au risiti halisi za duka haujapimwa.

`tools/corpus.py` na `tools/evaluate.py` hupima usahihi wa kila field kwa risiti zako mwenyewe. Risiti hizo hukaa kwenye folda ya `testing/`, ambayo haipandishwi GitHub. Risiti zilizomo kwenye `sample_receipts/` ni za kubuni.

---
**English:** a local Windows app that reads receipt photos, PDFs and bank transfer slips with two offline OCR engines (RapidOCR and Tesseract), sorts them into six kinds of document, has a person approve each one, and produces PDF and Word reports. Double-click `START.bat` to begin. All sample receipts in this repository are made up.

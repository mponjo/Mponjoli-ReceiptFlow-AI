# Mponjoli ReceiptFlow AI

Mfumo unaosoma picha na PDF za risiti kwenye kompyuta yako (Windows), unakuacha uhakiki kila risiti, kisha unatoa ripoti ya PDF na Word. Hakuna API za kulipia, na hakuna risiti inayotumwa nje ya kompyuta.

- Aina sita za hati: maduka, migahawa na hoteli, vituo vya mafuta, malipo ya simu na benki (Kiswahili), risiti za mkono, na ankara za A4. Aina inatambuliwa kutokana na maandishi ya hati, sio jina la faili.
- Risiti za manunuzi: muuzaji, namba ya risiti, tarehe, jumla, VAT, bidhaa moja moja. Mafuta: lita, bei ya lita, na hesabu inakaguliwa.
- Risiti za benki na simu za kutuma fedha: kiasi, lengo la muamala, mpokeaji, namba ya kumbukumbu (pamoja na QR code), tarehe, saa na hali ya muamala.
- Risiti za mkono: jina lililochapishwa linajazwa. Kilichoandikwa kwa mkono kinapendekezwa tu, na mtu anakihakiki.
- Tarehe, namba na kiasi vinasomwa tena na wasomaji wawili tofauti. Wasipokubaliana, sehemu inawekewa alama ya kutokuwa na uhakika.
- Namba inajazwa pale tu usomaji unapokubaliana. Vinginevyo inaachwa wazi ili mtu aijaze.
- Kila hati ina PDF yake yenye taarifa zote zilizosomwa. Sarafu isiyoandikwa kwenye hati haikisiwi.

**Kuanza:** pakua, fungua folda, bonyeza mara mbili `START.bat`. Maelezo kamili yapo kwenye [SOMA_KWANZA.md](SOMA_KWANZA.md).

**Majaribio**

    .venv\Scripts\python.exe tools\selftest.py
    .venv\Scripts\python.exe tools\selftest_transfer.py
    .venv\Scripts\python.exe tools\selftest_text.py
    .venv\Scripts\python.exe tools\selftest_tanzania.py
    .venv\Scripts\python.exe tools\selftest_long.py

**Usahihi uliopimwa (31 Desemba 2026, toleo 344c469).** Mtihani wa mara moja kwa risiti 329 halisi za hifadhidata za wazi ambazo hazikutumika kurekebisha mfumo:

| Aina | Risiti | Aina ya hati | Sehemu muhimu sahihi | Zilizosomwa vibaya |
|---|---:|---:|---:|---:|
| Maduka | 115 | 89.7% | 88.6% | 9.3% |
| Migahawa na hoteli | 181 | 99.1% | 84.7% | 11.0% |
| Ankara za A4 (za Marekani) | 32 | 100% | 100% | 0% |

- Sehemu muhimu ni muuzaji, tarehe, jumla na namba ya risiti. Jumla peke yake: 92.0%; tarehe: 94.1%; jina la muuzaji: 80.1%.
- Majibu ya kulinganisha ni ya hifadhidata zenyewe na hayakusahihishwa. Baadhi yake si sahihi, kwa hiyo usahihi halisi unaweza kuwa juu kidogo.
- Mafuta: risiti moja tu ilikuwa kwenye mtihani huu, haitoshi kutoa asilimia. Slip za benki: 19 za benki moja. Risiti halisi za mkono za Kiswahili hazijapimwa.
- Ndiyo maana kila risiti lazima ihakikiwe na mtu kabla ya kuingia kwenye ripoti.

`tools/bulk.py` husoma folda nzima ya risiti na huendelea ilipoishia ikikatika.

`tools/corpus.py` na `tools/evaluate.py` hupima usahihi wa kila field kwa risiti zako mwenyewe. Risiti hizo hukaa kwenye folda ya `testing/`, ambayo haipandishwi GitHub. Risiti zilizomo kwenye `sample_receipts/` ni za kubuni.

---
**English:** a local Windows app that reads receipt photos, PDFs and bank transfer slips with two offline OCR engines (RapidOCR and Tesseract), sorts them into six kinds of document, has a person approve each one, and produces PDF and Word reports. Double-click `START.bat` to begin. All sample receipts in this repository are made up.

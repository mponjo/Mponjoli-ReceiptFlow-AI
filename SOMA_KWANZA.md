# Mponjoli ReceiptFlow AI v3.0

Inasoma picha na PDF za risiti za manunuzi na risiti za benki/simu za kutuma fedha, wewe unahakiki na kuidhinisha, kisha inatoa ripoti ya PDF na Word (DOCX).
Kila kitu kinabaki kwenye kompyuta yako. Hakuna API za kulipia.

## 1. Kuanza
1. Fungua ZIP kwenye folda ya kawaida, mfano `C:\ReceiptFlow_v2`. Usiifungulie ndani ya ZIP, wala usiiweke juu ya v1.0.
2. Bonyeza mara mbili **START.bat**. Mara ya kwanza inahitaji internet kuweka packages. Baada ya hapo inafanya kazi offline.
3. Kama Python au Tesseract haipo, START.bat itauliza iiweke. Bonyeza `Y`. Ikishindikana:
   - Python 3.12: https://www.python.org/downloads/ (tiki "Add python.exe to PATH")
   - Tesseract: https://github.com/UB-Mannheim/tesseract/wiki (acha folda ya kawaida)
4. Browser itafungua `http://127.0.0.1:8766`. Usifunge dirisha jeusi unapofanya kazi.

## 2. Kutumia
1. Andika jina lako juu kulia. Linaandikwa kwenye historia ya kila mabadiliko.
2. Tengeneza mradi, kisha **Pakia** picha au PDF.
3. **Kagua**: linganisha kila risiti na picha yake, rekebisha, weka alama ya uthibitisho, bonyeza **Idhinisha**.
4. **Zinazofanana**: amua kama ni nakala au ni risiti tofauti. Hakuna kinachofutwa.
5. **Ripoti**: chagua lugha, bonyeza **Tengeneza PDF na Word**.

Faili la Word linafunguka pia kwenye Google Docs.

## 3. Mfumo unavyolinda namba
- Kila hati inasomwa na RapidOCR. Tarehe, namba na kiasi vinasomwa tena kutoka kwenye picha nyingine mbili za sehemu hiyo na kwa Tesseract. Usomaji usipokubaliana, sehemu inawekewa alama ya kutokuwa na uhakika na unaonyeshwa usomaji mwingine.
- Jumla inakubaliwa kuwa ya uhakika pale tu hesabu ya hati yenyewe inapoithibitisha (mfano kabla ya kodi + kodi, au lita × bei).
- Sarafu isiyoandikwa kwenye hati inaachwa wazi. Risiti isiyo ya TZS haiwezi kuidhinishwa.
- Namba ya "Ref", "Transaction ID" au namba mbili tofauti za risiti hazijazwi zenyewe. Zinaonyeshwa kama mapendekezo ili uchague.
- Risiti iliyofifia sana inaweza kuwa wazi yote. Ijaze kwa mkono ukiangalia picha.
- Mfumo bado unaweza kukosea herufi kwenye namba ya risiti (mfano `T` kuwa `1`). Ndiyo maana kila risiti lazima ihakikiwe na mtu.
- Risiti isiyo na jumla, tarehe au muuzaji haiwezi kuidhinishwa.
- PDF na Word hutoka kwenye data moja. Zikitofautiana na rekodi, zote mbili zinakataliwa.

## 3a. Aina sita za hati (mpya kwenye v3.0)
- Maduka, migahawa na hoteli, vituo vya mafuta, malipo ya simu na benki, risiti za mkono, ankara za A4. Aina inaonekana unapokagua.
- Bidhaa moja moja, lita na bei ya mafuta, ada na salio huonyeshwa chini ya fomu.
- Risiti ya mkono: kilichoandikwa kwa mkono kinapendekezwa tu. Hakiki kila sehemu ukiangalia picha.
- Ankara ya PDF yenye kurasa nyingi inasomwa kuwa hati moja.
- **PDF ya hati** inatoa taarifa zote za hati moja, pamoja na picha yake.

## 3b. Risiti za benki na simu
- Mfumo unatambua wenyewe risiti ya uhamisho wa fedha (mfano CRDB) na kusoma: kiasi, **lengo la muamala (Maelezo)**, mpokeaji na namba yake, aliyetuma, aina ya muamala, tarehe na saa, namba ya kumbukumbu, na hali ya muamala.
- Namba ya kumbukumbu inasomwa kutoka kwenye **QR code** ya risiti, na inalinganishwa na namba iliyoandikwa pamoja na tarehe na saa. Zisipolingana unapewa onyo.
- Risiti inayosema "Imewasilishwa Kuchakatwa" haithibitishi kwamba malipo yalikamilika. Ripoti inaonyesha idadi na jumla yake. Thibitisha kwenye taarifa ya benki.
- Risiti inayosema muamala umeshindikana haiwezi kuidhinishwa.
- Malipo mawili yenye namba tofauti za kumbukumbu hayahesabiwi kuwa nakala, hata kama picha zinafanana.
- Kama mfumo umekosea aina ya hati, ibadilishe kwenye **Aina ya hati** unapokagua.
- Tesseract ipo ndani ya folda `tesseract` ya mfumo huu. Usiifute.

## 4. Backup na kurejesha
- Kila START.bat inapofunguliwa, nakala ya database inawekwa `data\backups` (10 za mwisho).
- **Pakua backup** kwenye ukurasa wa miradi inatoa ZIP yenye database, risiti na ripoti.
- Kurejesha: funga mfumo, badilisha jina la folda `data` kuwa `data_old`, tengeneza `data` mpya, kisha fungua ZIP ya backup ndani yake.

## 5. Data ya v1.0
v2.0 inatumia folda na port yake, kwa hiyo v1.0 haiguswi na zote zinaweza kufanya kazi. Miradi ya v1.0 haihamishwi yenyewe.

## 6. Kujipima
Baada ya START.bat kufanya kazi mara moja, fungua Command Prompt kwenye folda hii na uandike:

    .venv\Scripts\python.exe tools\selftest.py
    .venv\Scripts\python.exe tools\selftest_transfer.py
    .venv\Scripts\python.exe tools\selftest_text.py
    .venv\Scripts\python.exe tools\selftest_tanzania.py
    .venv\Scripts\python.exe tools\selftest_long.py

Inatumia risiti za kubuni kwenye folda ya muda, na inajibu YES/NO. Data yako haiguswi.

## 6a. Folda yenye risiti nyingi
Kusoma mamia ya faili bila kuyapakia moja moja:

    .venv\Scripts\python.exe tools\bulk.py --out C:\matokeo\januari "C:\risiti\januari"

- Kila risiti inapata PDF yake ndani ya folda ya `--out`, na orodha ya yote iko kwenye `run.json`.
- Ukizima kompyuta katikati, andika amri ile ile tena: inaendelea ilipoishia, na hakuna faili linalosomwa mara mbili.
- `--look` inaonyesha imefika wapi. Faili zilizoshindikana zinaandikwa pamoja na sababu.
- Inatumia hifadhidata yake yenyewe. Risiti zako zilizomo kwenye mfumo haziguswi.
- Hizi ni risiti zilizosomwa, si zilizoidhinishwa. Zinazoingia kwenye ripoti ya matumizi lazima zihakikiwe na mtu.

## 7. Kupima na kuboresha usahihi kwa risiti zako
Folda ya `testing` ina risiti halisi na majibu sahihi (`ground_truth.json`). Haipandishwi GitHub.

1. Hakiki na uidhinishe risiti kwenye mfumo kwa **jina lako**. Zilizoidhinishwa na AI hazikubaliwi kuwa majibu sahihi.
2. `.venv\Scripts\python.exe tools\corpus.py add-approved` inaziongeza kwenye training, validation au test. Mgawanyo unaamuliwa na faili lenyewe.
3. `.venv\Scripts\python.exe tools\corpus.py build` inatengeneza picha zilizozungushwa, kufifishwa, kubanwa na PDF.
4. `.venv\Scripts\python.exe tools\evaluate.py --note "nilichobadilisha"` inapima kila field na kuandika ripoti mpya kwenye `testing\reports`.
5. Ongeza `--final` pale tu umemaliza kubadilisha, ili seti ya test ibaki bila kuguswa.

Mfumo haujifunzi wenyewe kwa siri: unapima na kuonyesha makosa, na mtu (au AI) anabadilisha kanuni kisha anapima tena.

---
**English:** unzip, double-click START.bat, press Y if it offers to install Python or Tesseract. Use the English button at the top right.
Every receipt must be checked and approved by a person before it enters a report.

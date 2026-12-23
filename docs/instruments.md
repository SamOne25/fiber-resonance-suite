# Common instruments

The program has been used with these instruments:

* Anritsu MS9740A (optical spectrum analyzer)
* Keysight 33500B (function generator)
* Tektronix DPO7354 (oscilloscope)

**None of the instruments below has been tested.** The list is based on their manuals (December
2026) and only says what to expect. If you use one of them, please
[tell us](https://github.com/SamOne25/fiber-resonance-suite/issues) whether it works, so that its
profile can be added. How to add one:
[New instrument with the help of an AI](user_guide.md#new-instrument-with-the-help-of-an-ai).

## Optical spectrum analyzers

| Instrument | What to expect | Manual |
|---|---|---|
| Anritsu MS9740B | copy a shipped profile and check it | – |
| Anritsu MS9710B / MS9710C (old) | needs a new profile | – |
| Yokogawa AQ6370C/D, AQ6373(B), AQ6375(B) | needs a new profile (give the unit of the wavelengths in `read_axis`) | [link](https://cdn.tmi.yokogawa.com/1/6057/files/IMAQ6370C-17EN.pdf) |
| Yokogawa AQ6370E | needs a new profile (give the unit of the wavelengths in `read_axis`) | [link](https://tmi.yokogawa.com/solutions/products/optical-measuring-instruments/optical-spectrum-analyzer/aq6370e-telecom-optical-spectrum-analyzer-600-1700-nm/) |
| Yokogawa AQ6374E, AQ6380 | needs a new profile (give the unit of the wavelengths in `read_axis`) | [link](https://cdn.tmi.yokogawa.com/1/9204/files/IMAQ6380-17EN.pdf) |
| Keysight / Agilent / HP 86140B series (86140B-86146B, discontinued) | needs a new profile (give the unit of the wavelengths in `read_axis`) | – |
| EXFO OSA20 | needs a new profile (give the unit of the wavelengths in `read_axis`) | [link](https://www-int.exfo.com/es/recursos/documentacion-tecnica/user-manuals/osa20-programming-guide) |
| Thorlabs OSA20xC, Redstone OSA30x | not possible (no text commands found) | – |
| APEX Technologies AP2xxx, AP1000 / OSA-APx | not possible (no text commands found) | [link](https://github.com/Apex-technologies/PyApex) |
| Coherent / II-VI / Finisar WaveAnalyzer | not possible (no text commands found) | [link](https://www.coherent.com/resources/application-note/networking/controlling-the-waveanalyzer-using-the-web-api.pdf) |

## Function and pulse generators

| Instrument | What to expect | Manual |
|---|---|---|
| Keysight / Agilent other 33500 models (33509B-33522B, 33521A, 33522A) | copy a shipped profile and check it | [link](https://www.keysight.com/au/en/assets/9018-03714/service-manuals/9018-03714.pdf) |
| Keysight 33600A (33611A-33622A) | copy a shipped profile and check it | [link](https://www.keysight.com/au/en/assets/9018-03714/service-manuals/9018-03714.pdf) |
| Keysight / Agilent 33220A, 33250A (old) | needs a new profile | [link](https://www.keysight.com/kr/ko/assets/7018-04850/configuration-guides/5992-0808.pdf) |
| Tektronix AFG31000 | copy a shipped profile and check it | [link](https://www.tek.com.cn/-/media/documents/077148803_afg31000_series_programmersmanual_nov2020.pdf) |
| Tektronix AFG3000 / AFG3000B / AFG3000C | copy a shipped profile and check it | – |
| Rigol DG1000Z | needs a new profile | – |
| Rigol DG800 Pro, DG900 Pro | needs a new profile | – |
| Siglent SDG series (SDG3000X read; SDG1000X/2000X/6000X expected alike) | not possible with a profile yet | – |
| Keysight / Agilent 81150A, 81160A (pulse generators) | needs a new profile | – |
| Rohde & Schwarz / Hameg HMF2525, HMF2550 (old) | needs a new profile | – |
| Berkeley Nucleonics 577 (pulse / delay generator) | not possible with a profile yet | [link](https://www.berkeleynucleonics.com/docs/bnc-model-577-user-manual.html) |
| Stanford Research Systems DG645 (delay generator) | not possible with a profile yet | [link](https://thinksrs.com/downloads/pdfs/manuals/DG645m.pdf) |

## Oscilloscopes

| Instrument | What to expect | Manual |
|---|---|---|
| Tektronix DPO7000 / DPO7000C (DPO7054-DPO7354C) | copy a shipped profile and check it | [link](https://www.tek.com/en/manual/oscilloscope/dpo70000sx-msodpo70000dx-msodpo70000c-dpo7000c-mso5000b-and-dpo5000b-series-programmer-manualmso5000) |
| Tektronix MSO/DPO5000(B), MSO/DPO70000 | copy a shipped profile and check it | [link](https://www.tek.com/en/manual/oscilloscope/dpo70000sx-msodpo70000dx-msodpo70000c-dpo7000c-mso5000b-and-dpo5000b-series-programmer-manualmso5000) |
| Tektronix 4/5/6 Series MSO | needs a new profile | [link](https://www.tek.com/en/manual/oscilloscope/4-5-6-series-mso-5-series-mso-mixed-signal-oscilloscope-077130513) |
| Keysight InfiniiVision 2000/3000/4000 X | needs a new profile | [link](https://www.keysight.com/upload/cmc_upload/All/4k_X-Series_prog_guide.pdf) |
| Keysight Infiniium (S, 9000, 90000 ...) | needs a new profile | [link](https://helpfiles.keysight.com/csg/d9300a/Help/Infiniium-PG/Content/Topics/Commands/WAVeform/a_introduction.htm) |
| Rohde & Schwarz RTB2000, RTM3000, RTA4000 | not possible with a profile yet | [link](https://scdn.rohde-schwarz.com/ur/pws/dl_downloads/pdm/cl_manuals/user_manual/1335_9090_01/RTM3000_UserManual_en_10.pdf) |
| Rohde & Schwarz RTO, RTE, RTO6 | not possible with a profile yet | [link](https://www.rohde-schwarz.com/ca/manual/rto6/) |
| Teledyne LeCroy MAUI scopes (WaveSurfer, WaveRunner, HDO, WavePro ...) | not possible with a profile yet | – |
| Rigol MSO5000, DS/MSO7000, DHO4000 | not possible with a profile yet | – |
| Siglent SDS2000X Plus, SDS5000X, SDS6000A | not possible with a profile yet | [link](https://int.siglent.com/u_file/document/SDS6000A_ProgrammingGuide_EN11B.pdf) |
| Siglent SDS1000X-E | not possible with a profile yet | [link](https://www.int.siglent.com/u_file/document/SDS1000%20Series&SDS2000X&SDS2000X-E_ProgrammingGuide_PG01-E02D.pdf) |
| Pico Technology PicoScope 6000 and others | not possible (no text commands found) | [link](https://www.picotech.com/download/manuals/picoscope-6000-series-a-api-programmers-guide.pdf) |

## What a profile cannot describe yet

* Oscilloscopes whose waveform queries contain the channel, or that send the scaling in one block or
  as constants (many Rohde & Schwarz, Siglent, LeCroy and Rigol models).
* Instruments that answer with several values in one text where only one is needed, and pulse
  generators that only know a period instead of a frequency.

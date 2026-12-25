# Ayuba Alli | Engineering Portfolio

**OpenGuard Labs · AI-assisted application reliability, payment workflow testing, API integration and software QA**

I work with founders and businesses to diagnose application issues, implement agreed fixes, and deliver reproducible test evidence.

These three independent, self-directed case studies use fictional data and intentionally faulty baselines. They are demonstrations of engineering and testing methods, not previous client engagements or claims of production readiness. No proprietary OpenGuard Pay code, devnet transaction material, client data, or real credentials are included.

## Selected work

| Case study | Business problem | Verified corrected behaviour |
|---|---|---|
| [01 · Checkout reliability](checkout-reliability/) | Payment events result in double access grants, incorrect amounts or incorrect state | 16/16 corrected tests |
| [02 · API integration reliability](api-integration-reliability/) | Supplier sync loses records or creates duplicates after errors | 16/16 corrected tests |
| [03 · Web application QA](web-app-qa/) | Users can read or change another tenant's data, or bypass roles | 20/20 corrected tests |

**62 executed tests:** 10 deliberately seeded baseline fault reproductions and 52 corrected-behaviour/regression tests, across three separate fixtures. Results describe the bounded examples only.

### 01 — Checkout reliability
[Source and test evidence](checkout-reliability/README.md) · [26-second walkthrough (MP4)](checkout-reliability/walkthrough.mp4) · [Sample client delivery report (PDF)](checkout-reliability/sample-client-delivery-report.pdf)

![Checkout reliability case study](checkout-reliability/case-study.png)

### 02 — API integration reliability
[Source and test evidence](api-integration-reliability/README.md) · [26-second walkthrough (MP4)](api-integration-reliability/walkthrough.mp4)

![API integration reliability case study](api-integration-reliability/case-study.png)

### 03 — Web application QA
[Source and test evidence](web-app-qa/README.md) · [26-second walkthrough (MP4)](web-app-qa/walkthrough.mp4)

![Web application QA case study](web-app-qa/case-study.png)

## Reproduce the results

Python 3.12 and its standard library. No external packages, network services, payments or API keys are required. Run each command from the repository root:

```sh
(cd checkout-reliability && python3 -m unittest -v)
(cd api-integration-reliability && python3 -m unittest -v test_sync_demo)
(cd web-app-qa && python3 -m unittest -v test_app)
```

The first two use SQLite and controlled fixtures; the third exercises a local HTTP test server using synthetic identities. See individual READMEs for design boundaries and limitations.

## Services

- Diagnose payment or API integration problems with reproducible evidence.
- Repair application workflows within an agreed scope.
- Perform functional, regression and access-control testing on authorized applications.
- Deliver a clear technical report and agreed retest.

[LinkedIn Services](https://www.linkedin.com/services/page/b686423496373a5080) · [Personal portfolio](https://allibaba.pages.dev/) · [OpenGuard Labs](https://openguardlabs.com/)

All samples reflect a founder-led, AI-assisted engineering workflow. They do not constitute an independent security assessment, certification, or guarantee.

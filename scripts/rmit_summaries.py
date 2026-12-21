"""Original paraphrased summaries of BNM RMiT clauses.

Source document: Bank Negara Malaysia Policy Document on Risk Management in
Technology (RMiT), BNM/RH/PD 028-98, issued 25 September 2026, effective
28 November 2025 (per paragraph 4.1 of the policy document).

Clause identifiers and S/G paragraph types are factual data extracted from the
official PDF by scripts/parse_rmit.py. All summaries in this file are original
paraphrases written for this project; no verbatim clause text is reproduced.

Type legend:
  S = mandatory requirement ("must" / "shall")
  G = guidance or encouraged practice ("should" / "may")
"""

SECTION_TITLES = {
    8: "Governance",
    9: "Technology Risk Management",
    10: "Technology Operations Management",
    11: "Cybersecurity Management",
    12: "Digital Services",
    13: "Technology Audits",
    14: "External Party Assurance",
    15: "Security Awareness and Education",
    16: "Notification for Technology-Related Applications",
    17: "Consultation and Notification related to Cloud Services and Emerging Technologies",
    18: "Assessment and Gap Analysis",
}

# Expected clause counts per section (verified against parser output).
SECTION_COUNTS = {8: 7, 9: 5, 10: 57, 11: 20, 12: 9, 13: 4, 14: 2, 15: 3, 16: 7, 17: 5, 18: 2}

# The ten guidance (G) paragraphs; every other clause is mandatory (S).
G_CLAUSES = {"10.9", "10.14", "10.15", "10.33", "10.38", "10.51", "11.7", "13.4", "16.7", "17.3"}

SUMMARIES = {
    # Section 8: Governance
    "8.1": (
        "The board establishes and approves a technology risk appetite aligned with the institution's overall "
        "risk appetite statement, approving risk tolerances for technology-related events, designating risk owners "
        "with criteria and authority for accepting residual risk, ensuring key risk indicators are monitored against "
        "tolerance, assuring adequate resourcing, and reviewing the appetite at regular intervals as the risk "
        "environment changes."
    ),
    "8.2": (
        "Board oversight duties include approving and reviewing IT and cybersecurity strategic plans covering at "
        "least three years; endorsing and overseeing implementation of the technology risk management framework "
        "(TRMF) and cyber resilience framework (CRF); requiring senior management to demonstrate robust, adequately "
        "resourced risk assessments for critical IT systems and emerging technologies; ensuring IT frameworks and "
        "policies are reviewed at least every three years with depth commensurate with operational complexity; and "
        "ensuring the risk framework supports sound assessment of technology-related applications submitted to BNM."
    ),
    "8.3": (
        "The board designates a board-level committee to support oversight of technology matters. The committee must "
        "include at least one member with technology experience and competencies; it may be an existing committee or "
        "a newly established one, and where separate from the Board Risk Committee, an appropriate interface with the "
        "BRC is required for enterprise-level oversight."
    ),
    "8.4": (
        "To foster effective board-level discussion, the board obtains regular updates on technology risk and cyber "
        "threats, allocates sufficient time to discuss cyber risks - including strategic, reputational and liquidity "
        "impacts and consequences of extreme cyber incidents for stakeholders, supported by external expertise where "
        "appropriate - and participates in cybersecurity awareness and training programmes."
    ),
    "8.5": (
        "The board audit committee is responsible for the effectiveness of the internal technology audit function: "
        "ensuring audit staff competence, reviewing the scope, procedures and frequency of technology audits, and "
        "overseeing prompt closure of corrective actions addressing technology control gaps."
    ),
    "8.6": (
        "Senior management bears primary responsibility for day-to-day management of technology and cyber risks. It "
        "must implement the board-approved TRMF and CRF through policies and procedures consistent with approved risk "
        "appetite and tolerance; ensure crisis management plans for service disruptions escalate recovery actions "
        "promptly with regard to customer impact (disruption duration, affected customers, transaction volumes and "
        "values); and provide the board regular updates on key performance indicators and risk controls."
    ),
    "8.7": (
        "Senior management establishes a cross-functional committee - including senior representatives from cyber, "
        "technology and major business units - to guide technology plans and operations. The committee oversees "
        "formulation and implementation of the strategic technology plan and related policies, provides timely board "
        "updates on key technology matters, and approves deviations from technology policies only after robust risk "
        "assessment, with material deviations reported to the board."
    ),
    # Section 9: Technology Risk Management
    "9.1": (
        "The technology risk management framework (TRMF) must be an integral part of the institution's enterprise "
        "risk management framework."
    ),
    "9.2": (
        "The TRMF must cover: a clear definition of technology risk; assigned responsibilities, governance and "
        "reporting arrangements across levels and functions; identification of technology risks including those from "
        "new or emerging technologies; classification of information assets and systems by criticality; risk "
        "measurement and assessment methodologies; controls and mitigations; continuous monitoring for material "
        "risks; an information system keeping the technology risk profile current; identification of key resources "
        "and interdependencies, including critical third-party providers and their connected (Nth) parties; scenario "
        "analysis to strengthen readiness to resume critical systems under severe conditions; and incident management "
        "policies that minimise disruption impact on customers."
    ),
    "9.3": (
        "An independent, enterprise-wide technology risk management function must be established to implement the TRMF "
        "and CRF, advise on critical technology projects with timely escalation of issues affecting risk tolerance, "
        "and provide independent views to the board and senior management on third-party assessments such as data "
        "centre and network resilience assessments and assurance for new or enhanced digital services."
    ),
    "9.4": (
        "The institution must designate a Chief Information Security Officer (CISO), regardless of title, accountable "
        "for the technology risk management function, with sufficient authority, independence and resources. The CISO "
        "must be independent from day-to-day technology operations, apprise the board and senior management of current "
        "and emerging technology risks affecting the institution's risk profile, possess technical skills in core and "
        "emerging technologies plus expertise in audit, governance, risk management, strategy execution and third "
        "party risk, and be appropriately certified. The CISO serves as the point of contact with BNM on technology "
        "matters."
    ),
    "9.5": (
        "The CISO is responsible for adequate protection of the institution's information assets and technologies: "
        "formulating policies that implement the TRMF and CRF, enforcing compliance with those policies, frameworks "
        "and technology-related regulatory requirements, and advising senior management on technology risk and "
        "security matters, including developments in the security risk profile relevant to business and operations."
    ),
    # Section 10: Technology Operations Management
    "10.1": (
        "Technology projects must be governed commensurate with their risk and complexity, including project "
        "oversight roles and responsibilities, authority and reporting structures, and risk assessments throughout "
        "the project life cycle."
    ),
    "10.2": (
        "Project risk assessments must identify key risks arising from technology project implementation - both "
        "risks to successful delivery and broader operational impact if a project fails - covering at minimum: "
        "adequacy and competency of resources including vendors and the number, size and duration of concurrent "
        "projects; system complexity such as unproven or unfamiliar technology, integration, vendor-proprietary "
        "stacks, large-scale data migration and extensive customisation; adequacy of security controls across the "
        "life cycle; comprehensiveness of user requirement specifications; robustness of testing strategies; "
        "appropriateness of deployment and fallback strategies; and disaster recovery operational readiness after "
        "implementation."
    ),
    "10.3": (
        "The board and senior management must receive and review timely reports on project risk management "
        "throughout the implementation of significant projects, with more stringent governance - more frequent "
        "reporting, experienced project managers and sponsors, milestone reviews and independent quality assurance - "
        "for large-scale or critical-system projects."
    ),
    "10.4": (
        "A technology architecture framework must guide the design, planning, implementation and governance of the "
        "enterprise technology architecture. It must provide a comprehensive view of technology with baseline "
        "components and rationale; an overall technical design describing infrastructure, interconnectivity, "
        "dependencies and security controls sufficient to identify single points of failure; mapping to business "
        "functions, organisation units, applications and data to enable business impact analysis; principles "
        "governing network infrastructure design, technology controls and IT security policies; and longer-term "
        "priorities guiding its evolution."
    ),
    "10.5": (
        "A secure system development life cycle (SDLC) methodology must be adopted, covering requirement, design, "
        "development, testing, deployment, change management, maintenance and decommissioning phases, and integrated "
        "with enterprise architecture, risk management practices, and security principles ensuring confidentiality, "
        "integrity and availability of customer and counterparty information, including segregation of duties across "
        "the SDLC."
    ),
    "10.6": (
        "Rapid system development methodologies such as DevOps must meet enterprise security, governance and "
        "compliance requirements; IT security compliance reviews must be automated - covering prevention of "
        "unauthorised access and discovery and testing of security vulnerabilities - to ensure secure release of new "
        "IT services."
    ),
    "10.7": (
        "The production environment must be physically segregated from development and testing environments to "
        "mitigate unauthorised changes to production systems; where cloud environments are used, the environments "
        "must not run on the same virtual host."
    ),
    "10.8": (
        "A sound methodology for rigorous system testing before deployment must be established so that systems meet "
        "user requirements and perform robustly; where sensitive test data is used, proper authorisation procedures "
        "and measures preventing unauthorised disclosure are required."
    ),
    "10.9": (
        "System testing scope may include unit, integration, user acceptance, application security, stress and load, "
        "regression, and exception and negative testing, where applicable."
    ),
    "10.10": (
        "Changes to the source code of critical systems must undergo adequate source code review to ensure code is "
        "secure and developed in line with recognised coding practices before any change is introduced."
    ),
    "10.11": (
        "System changes must be independently reviewed and approved through established procedures, and contingency "
        "plans for unsuccessful implementation of material changes must be established and tested to minimise "
        "business disruption."
    ),
    "10.12": (
        "For critical systems developed or maintained by third-party providers, contractual obligations must require "
        "the provider to give sufficient notice of changes that may impact IT systems, demonstrate secure-by-design "
        "principles in its development methodology to prevent cyber risk propagation across the supply chain, and "
        "keep source code readily accessible for business continuity."
    ),
    "10.13": (
        "Decommissioning of critical systems must minimise adverse impact on customers and business operations, "
        "including establishing and testing contingency plans for unsuccessful decommissioning."
    ),
    "10.14": (
        "Automated tools may be deployed for software development, testing, deployment, change management, code "
        "scanning and version control to facilitate timely security assessment of critical systems amid growing IT "
        "complexity and emerging cyber threats."
    ),
    "10.15": (
        "Where third-party software is used, institutions should consider the risks and impacts of cyber supply chain "
        "incidents on business operations; they may adopt a Software Bill of Materials (SBOM) for automated "
        "identification and continuous monitoring of vulnerabilities in third-party components, and establish "
        "open-source software security policies covering secure repository access, leakage monitoring, secure coding, "
        "robust testing and timely vulnerability assessment."
    ),
    "10.16": (
        "Robust policies must be developed and implemented to identify and reduce shadow IT risks - unauthorised use "
        "of hardware, software or services outside IT department oversight."
    ),
    "10.17": (
        "No system, including digital services, may run with known security vulnerabilities, on outdated platforms "
        "or end-of-life (EOL) technology. Institutions must maintain current security hardening baselines, "
        "continuously monitor and deploy patches timely, identify and plan remediation for systems approaching EOL, "
        "and obtain management approval - supported by thorough risk assessment, a clear phase-out timeline and at "
        "least annual review - for any exception permitting continued use of unsupported or outdated technology."
    ),
    "10.18": (
        "A patch and EOL management framework must be established covering identification and risk assessment of "
        "vulnerabilities arising from undeployed patches or EOL systems; criteria, priority and turnaround times for "
        "patch deployment by vulnerability severity; compatibility testing before deployment to minimise disruption "
        "to connected systems; an end-to-end workflow with approval, testing, monitoring and tracking; and end-user "
        "awareness for orderly transition."
    ),
    "10.19": (
        "The effectiveness and security of technology in use must be continually monitored, incorporating "
        "developments that may disrupt existing security controls (such as quantum computing). The board must receive "
        "advice on the impact of the evolving technology landscape; a long-term strategy with competent resources - "
        "including responses to new cyber adversary tactics - must be formulated; and a migration roadmap must "
        "preserve security and reliability of the technology infrastructure."
    ),
    "10.20": (
        "A robust cryptography policy must promote strong cryptographic controls for protecting important data, "
        "addressing at minimum: industry standards for encryption algorithms, message authentication, hash functions, "
        "digital signatures and random number generation; secure key lifecycle management from generation through "
        "destruction; at least annual review of cryptographic standards and algorithms in use for critical systems "
        "and customer-facing applications; an IT asset inventory extended to all cryptographic tools with rationale "
        "and application mapping; and developed and tested compromise-recovery plans covering escalation, key "
        "regeneration, interim measures and containment."
    ),
    "10.21": (
        "Due diligence must be conducted and cryptographic controls evaluated for the technology used, to protect "
        "the confidentiality, integrity, authentication, authorisation and non-repudiation of information. Except "
        "for non-critical systems or applications without customer information, the institution must retain "
        "ownership and control of encryption keys (itself or via an independent key custodian) to minimise the risk "
        "of unauthorised access to data; where it does not generate its own keys, robust controls and processes "
        "adhering to relevant industry standards must manage them securely; reliance on third-party assessments "
        "must be consistent with the institution's risk appetite and tolerance; and due regard must be given to "
        "the system resources required to support cryptographic controls and the reduced network traffic visibility "
        "of encrypted data."
    ),
    "10.22": (
        "Cryptographic controls must be based on the effective implementation of suitable cryptographic protocols - "
        "both secret and public key protocols - reflecting a high degree of protection to the applicable keys. "
        "Protocol selection must be based on recognised international standards and tested accordingly. Commensurate "
        "with the level of risk, secret and private key storage and encryption/decryption computation must be "
        "undertaken in a protected environment supported by a hardware security module (HSM), trusted execution "
        "environment (TEE) or similarly secured devices."
    ),
    "10.23": (
        "Public cryptographic keys must be stored in certificates issued by a Certificate Authority appropriate to "
        "the level of risk; certificates associated with customers must be issued by recognised Certificate "
        "Authorities. Authentication and signature protocols using such certificates must be subject to strong "
        "protection so that use of the corresponding private keys is legally binding and irrefutable. Initial "
        "issuance and subsequent renewal of certificates must be consistent with industry best practices and "
        "applicable legal/regulatory specifications."
    ),
    "10.24": (
        "The resilience and availability objectives of data centres must be specified to effectively support the "
        "institution's business recovery objectives."
    ),
    "10.25": (
        "Data centres must have redundant capacity components and multiple distribution paths serving the computer "
        "equipment, eliminating any single point of failure for effective achievement of the identified business "
        "recovery objectives."
    ),
    "10.26": (
        "Critical systems must be hosted in a dedicated space intended for production data centre usage that is "
        "physically secured from unauthorised access and not located in a disaster-prone area. There must be no "
        "single point of failure in the design and connectivity of critical production data centre components - "
        "including hardware, electrical utility, thermal management and infrastructure - which must receive adequate "
        "maintenance and holistic, continuous monitoring with timely alerts on faults and indicators of potential "
        "issues."
    ),
    "10.27": (
        "Adequate control procedures must be established for data centre operations, including deployment of relevant "
        "automated tools for batch processing management to ensure timely and accurate batch processes. These "
        "procedures must also cover implementing changes in the production system, error handling, and management of "
        "other exceptional conditions."
    ),
    "10.28": (
        "Incompatible activities must be segregated in the data centre operations environment to prevent unauthorised "
        "activity - for example, system development activities must be segregated from data centre operations. Where "
        "vendors' or programmers' access to the production environment is necessary, such activities must be properly "
        "authorised and monitored."
    ),
    "10.29": (
        "System capacity needs must be well planned and managed with due regard to peak processing periods, business "
        "growth plans and technology architecture changes."
    ),
    "10.30": (
        "Real-time monitoring mechanisms must be established to track capacity utilisation and performance of key "
        "processes and services (for example batch runs and backup processes). These mechanisms must provide "
        "actionable alerts to administrators enabling timely detection and resolution of service interruptions, and "
        "the monitoring scope, metrics and thresholds must be updated periodically to remain effective."
    ),
    "10.31": (
        "Resilience of key digital services (such as balance enquiry for deposit accounts, domestic interbank fund "
        "transfers, DuitNow, FPX, RENTAS, bill payments and overseas fund transfers) and delivery channels (internet "
        "banking, mobile banking, debit card or ATM where relevant) must be enhanced through: (a) implementing "
        "effective mechanisms by 30 September 2027 to provide early signals or warning of service degradation or "
        "intermittent failures - detecting failed transactions and measuring service availability more accurately "
        "(distinguishing technical problems from customer inactivity or aborts), monitoring the number of affected "
        "customers and transaction volumes during disruptions to measure impact extent and severity, and immediately "
        "escalating to senior management when disruptions affect 5% or more of expected daily customers or "
        "transaction volumes; (b) conducting regular reviews to identify and mitigate potentially vulnerable IT "
        "system interdependencies that could cause simultaneous interruptions across multiple digital services or "
        "delivery channels; and (c) establishing stand-in processing arrangements by 30 September 2027 and deploying "
        "them during disruptions to ensure continuity of services - prioritising the least substitutable services and "
        "channels, and ensuring customers are well informed on terms of use (such as transaction limits), associated "
        "risks, allocation of responsibilities between parties, and mitigation actions against fraud risks."
    ),
    "10.32": (
        "For critical systems where there is a reasonable expectation for immediate delivery of service to customers "
        "or dealings with counterparties, the systems must be designed for high availability: cumulative unplanned "
        "downtime affecting the interface with customers or counterparties must not exceed 4 hours on a rolling "
        "12-month basis, with a maximum tolerable downtime of 120 minutes per incident."
    ),
    "10.33": (
        "Eligible e-money issuers, non-bank registered merchant acquirers and intermediary remittance institutions "
        "that have not been designated as a National Critical Information Infrastructure (NCII) entity are encouraged "
        "to implement the measures provided in paragraph 10.31."
    ),
    "10.34": (
        "Diversity in technology must be prioritised to enhance resilience, ensuring critical systems infrastructure "
        "is not excessively exposed to similar technology risks. Diversity may include different technology "
        "architecture designs and applications, technology platforms and network infrastructure."
    ),
    "10.35": (
        "During interruptions of digital services or delivery channels - including performance degradation or "
        "intermittent failures - the institution must respond promptly and effectively to minimise customer impact: "
        "(a) ensuring timely escalation and decision-making to resume services promptly via alternative arrangements "
        "and stabilise performance within the paragraph 10.32 timeframe under all plausible scenarios; (b) defining "
        "clear accountabilities for managing performance degradation issues and formalising arrangements with third "
        "party service providers for effective coordination and timely recovery to normal performance levels; "
        "(c) establishing a communication plan for service interruptions that immediately informs affected "
        "customers, properly manages a high volume of customer feedback, provides frequent updates on recovery "
        "efforts, and gives actionable information on available alternatives for customers with urgent needs; "
        "(d) providing customers a convenient means of checking the availability of digital services, which may "
        "include publishing real-time availability and performance status on the corporate website; and (e) "
        "disclosing the track record of service availability quarterly within 15 calendar days of quarter-end, "
        "beginning from 15 October 2027."
    ),
    "10.36": (
        "A reliable, scalable and secure enterprise network must be designed and implemented to support business "
        "activities, including future growth plans."
    ),
    "10.37": (
        "Network services for critical systems must be reliable and free of any single point of failure, protecting "
        "the critical systems against potential network faults and cyber threats."
    ),
    "10.38": (
        "The control measures to prevent network faults as referred to in paragraph 10.37 are expected to include "
        "component redundancy, service diversity and alternate network paths."
    ),
    "10.39": (
        "Real-time network bandwidth monitoring processes and corresponding network service resilience metrics must "
        "be established to flag any over-utilisation of bandwidth and system disruptions due to bandwidth congestion "
        "and network faults, including traffic analysis to detect trends and anomalies."
    ),
    "10.40": (
        "Network services supporting critical systems must be designed and implemented to ensure the "
        "confidentiality, integrity and availability of data."
    ),
    "10.41": (
        "A network design blueprint must be established and maintained identifying all internal and external network "
        "interfaces and connectivity, highlighting both physical and logical connectivity between network components "
        "and network segmentations."
    ),
    "10.42": (
        "Sufficient and relevant network device logs must be retained for investigations and forensic purposes for at "
        "least three years."
    ),
    "10.43": (
        "Appropriate safeguards must be implemented to minimise the risk of a system compromise in one entity "
        "affecting other entities within the group; such safeguards may include establishing logical network "
        "segmentation separating the financial institution from other entities within the group."
    ),
    "10.44": (
        "A robust backup strategy and procedures must be established to meet business recovery objectives. At a "
        "minimum: (a) backup and restoration procedures effectively managing the backup data life cycle; (b) an "
        "adequate number of backup copies of all critical data, updated operating system software, production "
        "programs, system utilities, master and transaction files and event logs for recovery purposes; (c) backup "
        "media stored in an environmentally secure and access-controlled backup site; (d) secure storage and "
        "transportation of sensitive data in removable media meeting the minimum controls specified in Appendix 1 or "
        "equivalent; (e) periodic testing of backup and restoration procedures to validate recovery capabilities, "
        "with prompt remedial actions to fix the root cause of unsuccessful backups; and (f) an independent risk "
        "assessment of end-to-end backup storage and delivery management ensuring existing controls adequately "
        "protect sensitive data at all times."
    ),
    "10.45": (
        "A tamper-proof backup arrangement and an isolated recovery environment must be established to enable timely "
        "resumption of critical banking and payment services within the institution's tolerable level in the event of "
        "destructive cyber-attacks such as widespread data loss caused by ransomware."
    ),
    "10.46": (
        "The board and senior management must exercise effective oversight and address associated risks when engaging "
        "third party service providers for critical technology functions and systems. The financial institution "
        "remains accountable for managing all risks arising from such engagements, ensuring the security and "
        "reliability of technology services in compliance with all relevant regulatory requirements prescribed in "
        "the policy document."
    ),
    "10.47": (
        "Due diligence must be conducted on a third party service provider prior to on-boarding or engagement and "
        "throughout the service engagement, ensuring business performance and recovery objectives remain unimpaired "
        "while considering the latest risk environment; at a minimum the range of risks outlined in Appendix 8 must "
        "be considered. Engagements meeting the definition of outsourcing must also adhere to the policy document on "
        "Outsourcing."
    ),
    "10.48": (
        "A Service Level Agreement (SLA) must be established when engaging a third party service provider. At a "
        "minimum the SLA shall contain: (a) access rights for the regulator and any party appointed by the financial "
        "institution to examine any activity or entity - including access to any record, file or data, management "
        "information and the minutes of all consultative and decision-making processes; (b) requirements for "
        "sufficient prior notice of any substantial sub-contracting; (c) a written undertaking on compliance with "
        "secrecy provisions under relevant legislation, with integrity and confidentiality provisions binding the "
        "provider even after the engagement has ended; (d) disaster recovery and backup capability arrangements where "
        "applicable; (e) service level objectives for uptime or availability; (f) arrangements to secure business "
        "continuity in the event of exit or termination, including ensuring data residing with the provider is "
        "recoverable in a timely manner; (g) responsibility to promptly disclose and notify the institution of any "
        "service disruptions or cyber incidents affecting the institution or its customer data within the provider's "
        "or sub-contractors' environment; (h) requirements to comply with relevant internationally recognised "
        "standards and ensure key staff keep their skills up-to-date with relevant certifications; and (i) "
        "requirements for participation in the institution's security awareness and education programme where "
        "appropriate."
    ),
    "10.49": (
        "A roadmap must be formulated to achieve continuous monitoring of a third party service provider's "
        "cybersecurity posture, obtaining real-time insights for effective incident management. The institution "
        "shall: (a) measure the IT infrastructure footprint and the customer information accessible to third parties "
        "and regularly manage these external stress state exposures to mitigate cyber-attack surfaces; (b) adopt "
        "leading security policies and controls mitigating product-specific third party risks; (c) ensure incident "
        "response plans incorporate protocols with providers to detect and contain the adverse impact of security "
        "vulnerabilities resulting from software updates; (d) define a priority set of security controls requiring "
        "more frequent assurance assertions from providers; (e) monitor technology and cyber incident information "
        "disclosed by providers at a higher frequency; (f) implement technology solutions to automate metric testing; "
        "and (g) establish processes to respond to breached thresholds, including investigating failed assertions and "
        "remedying control gaps."
    ),
    "10.50": (
        "The inherent risk of adopting cloud services must be fully understood, and a comprehensive risk assessment "
        "conducted prior to cloud adoption considering the inherent architecture of cloud services that leverages the "
        "sharing of resources and services across multiple tenants over the Internet. The assessment must "
        "specifically address: (a) sophistication of the deployment model; (b) migration of existing systems to cloud "
        "infrastructure; (c) location of cloud infrastructure including potential geo-political and legal risks that "
        "may impede compliance with legal or regulatory requirements; (d) multi-tenancy or data commingling; "
        "(e) vendor lock-in and application portability or interoperability; (f) ability to customise security "
        "configurations of the cloud infrastructure for a high level of data and technology system protection; "
        "(g) exposure to cyber-attacks via cloud service providers; (h) termination of a cloud service provider "
        "including the ability to secure the institution's data following termination; (i) demarcation of "
        "responsibilities, limitations and liability of the provider; and (j) ability to meet regulatory requirements "
        "and international standards on cloud computing on a continuing basis."
    ),
    "10.51": (
        "For critical systems hosted on a public cloud, the institution is expected to consider the common key risks "
        "and control measures specified in Appendix 10. Where alternative risk management practices depart from the "
        "measures outlined in Appendix 10, the institution is expected to be prepared to explain and demonstrate to "
        "BNM that these alternatives are at least as effective as, or superior to, the Appendix 10 measures."
    ),
    "10.52": (
        "Appropriate safeguards must be implemented on customer and counterparty information and proprietary data "
        "when using cloud services to protect against unauthorised disclosure and access. This includes retaining "
        "ownership, control and management of all data pertaining to customer and counterparty information, "
        "proprietary data and services hosted on the cloud, including the relevant cryptographic keys management."
    ),
    "10.53": (
        "An access control policy must be implemented for the identification, authentication and authorisation of all "
        "users to IT assets and data. The level of granularity defined in the policy must be commensurate with the "
        "level of risk of unauthorised access to its IT assets."
    ),
    "10.54": (
        "The following access control principles must be adhered to: (a) a default 'deny all' access control policy, "
        "where all access to IT assets must be explicitly authorised; (b) least-privilege access rights on a "
        "need-to-have basis, granting only the minimum sufficient permissions to legitimate users; (c) time-bound "
        "access restricting access to a specific period based on the nature of work; (d) segregation of incompatible "
        "functions so that no single person is responsible for an entire operation that may provide the ability to "
        "independently modify, circumvent or disable system security features - covering combinations such as system "
        "development and technology operations, security administration and system administration, network operation "
        "and network security, and the IT operations environment; (e) criteria for activities that require dual "
        "authorisation control; and (f) robust user authorisation and authentication based on the criticality of IT "
        "assets - stronger authentication for critical activities and higher-risk environments such as remote access, "
        "credentials provisioned with a robust identity verification method to prevent impersonation risks, and online "
        "credentials uniquely linked to a single user to ensure clear accountability in access to confidential IT "
        "assets."
    ),
    "10.55": (
        "Multi-factor authentication (MFA) that can defend against social engineering attacks must be employed for "
        "authenticating user access to critical systems, combining two or more of knowledge factors, inherent factors "
        "(such as biometric characteristics) or possession factors (such as security keys and tokens)."
    ),
    "10.56": (
        "A user access matrix must be established outlining access rights, user roles or profiles, and the "
        "authorising and approving authorities; the matrix must be periodically reviewed and updated."
    ),
    "10.57": (
        "Access controls to enterprise-wide systems must be effectively managed and monitored; anomalies must be "
        "flagged for prompt investigations to contain any cyber incidents; and user activities in critical systems "
        "must be logged for audit and investigations, with activity logs maintained for at least three years and "
        "regularly reviewed in a timely manner."
    ),
    # Section 11: Cybersecurity Management
    "11.1": (
        "There must be an enterprise-wide focus on effective cyber risk management, reflecting the collective "
        "responsibility of business and technology lines for managing cyber risks."
    ),
    "11.2": (
        "A cyber resilience framework (CRF) must be developed that clearly articulates governance for managing cyber "
        "risks, cyber resilience objectives and risk tolerance, with due regard to the evolving cyber threat "
        "environment. CRF objectives shall include ensuring operational resilience against extreme but plausible "
        "cyber-attacks, and the framework must support effective identification, protection, detection, response and "
        "recovery (IPDRR) of systems and data hosted on-premises or by third party service providers against internal "
        "and external cyber-attacks."
    ),
    "11.3": (
        "The CRF must consist at a minimum of: (a) an institutional understanding of the overall cyber risk context "
        "in relation to business and operations, exposure to cyber risks and current cybersecurity posture; "
        "(b) identification, classification and prioritisation of critical systems, information, assets and "
        "interconnectivity (with internal and external parties) for a complete and accurate view of information "
        "assets, critical systems, interdependencies and the cyber risk profile; (c) identification of cybersecurity "
        "threats, vulnerabilities and countermeasures to secure digital service delivery against cyber-attacks and "
        "contain reputational damage that can undermine confidence; (d) enhanced layers of cyber defence with "
        "reference to the latest international standards and sound practices such as zero-trust principles, "
        "defense-in-depth through micro-segmentation and security by design, protecting data, infrastructure and "
        "assets against evolving cyber threats; (e) timely detection of cybersecurity incidents through continuous "
        "surveillance and monitoring; (f) detailed incident handling policies and procedures and a crisis response "
        "management playbook supporting swift recovery from cyber incidents and containment of damage from a "
        "security breach; (g) policies and procedures for timely and secure information sharing and collaboration "
        "with other financial institutions and participants in financial market infrastructure to strengthen cyber "
        "resilience and fraud prevention; (h) a centralised automated tracking system to manage the technology asset "
        "inventory; and (i) a cyber risk management function analysing actual and potential cyber threats, providing "
        "risk assessments and timely escalation of high-risk cyber threats to senior management and the board - "
        "performed by an in-house dedicated team or by leveraging the parent or group."
    ),
    "11.4": (
        "Financial institutions designated as National Critical Information Infrastructure (NCII) entities pursuant "
        "to the Cyber Security Act 2024 must ensure compliance with the requirements and guidelines applicable to "
        "NCII, including any additional directives and standards issued by the National Cyber Security Agency "
        "(NACSA)."
    ),
    "11.5": (
        "Robust control measures as outlined in Appendix 5 must be adopted to enhance resilience to cyber-attacks."
    ),
    "11.6": (
        "A realistic 'Red Team' simulation attack on infrastructure must be conducted at least once every three years "
        "to proactively identify and manage potential vulnerabilities. A Red Team exercise is a controlled attempt to "
        "rigorously evaluate security defences, resilience and response capabilities, in which information security "
        "experts simulate the tactics, techniques and procedures of potential adversaries with minimal knowledge and "
        "impact on operations."
    ),
    "11.7": (
        "Crowdsourced security testing programmes may be implemented as a complement to existing security assessments "
        "to thoroughly test the security of the IT environment; where such a programme is run, reputable and credible "
        "service providers must be engaged to facilitate it."
    ),
    "11.8": (
        "Clear responsibilities for cybersecurity operations must be established, including implementing appropriate "
        "mitigating measures in the conduct of business corresponding to each phase of the cyber-attack lifecycle: "
        "(a) reconnaissance; (b) weaponisation; (c) delivery; (d) exploitation; (e) installation; (f) command and "
        "control; and (g) exfiltration."
    ),
    "11.9": (
        "Continuous and proactive monitoring and timely detection of anomalous activities in technology infrastructure "
        "must be ensured to prevent potential compromise of security controls or weakening of the security posture. "
        "This shall include: (a) establishing a Security Operations Center (SOC) supported by competent resources and "
        "equipped with the necessary tools and technologies for proactive monitoring of the technology security "
        "posture; (b) ensuring the monitoring scope covers all critical systems including supporting infrastructure; "
        "and (c) conducting regular review of the security posture via vulnerability assessment and penetration "
        "testing in line with Appendix 5."
    ),
    "11.10": (
        "A process must be established to collect, analyse and evaluate cyber threat information in relation to the "
        "institution's environment ('cyber threat intelligence') to promptly detect cyber threats, including data "
        "breach incidents and the spread of misleading information about the institution over the Internet - "
        "including the capability to collect and correlate such information from sources such as social media and the "
        "dark web."
    ),
    "11.11": (
        "Appropriate response must be established to investigate and respond to flagged anomalous activities based on "
        "their level of complexity."
    ),
    "11.12": (
        "Comprehensive cyber crisis management policies and procedures must be established that incorporate "
        "cyber-attack scenarios and responses in the organisation's overall crisis management plan, escalation "
        "processes, business continuity and disaster recovery planning. This includes developing a clear "
        "communication plan for engaging shareholders, regulatory authorities, customers and employees in the event "
        "of a cyber incident."
    ),
    "11.13": (
        "A comprehensive Cyber Incident Response Plan (CIRP) must be established and implemented, addressing: "
        "(a) Preparedness - a clear governance process, reporting structure and roles and responsibilities of the "
        "Cyber Emergency Response Team (CERT), as well as invocation and escalation procedures in the event of an "
        "incident; (b) Detection and analysis - effective and expedient processes for identifying points of "
        "compromise, assessing the extent of damage and preserving sufficient evidence for forensics purposes, "
        "including competency in handling threat actor claims by confirming legitimacy and extent of the incident and "
        "uncovering further details on the threat actor; (c) Containment and eradication - identifying and "
        "implementing remedial actions to prevent or minimise damage, contain and remove known threats and resume "
        "business activities; (d) Recovery - implementing multiple strategies including contingency plans as part of "
        "incident recovery to swiftly resume business operations and significantly enhance redundancy and resilience; "
        "and (e) Post-incident activity - conducting post-incident reviews incorporating lessons learned and "
        "developing long-term risk mitigations."
    ),
    "11.14": (
        "Relevant CERT members must be conversant with the incident response plan and handling procedures and remain "
        "contactable at all times."
    ),
    "11.15": (
        "A secure and reliable out-of-band communication infrastructure must be established for both internal and "
        "external stakeholders to ensure continued coordination and communication if the primary communication "
        "infrastructure is compromised or rendered unavailable during a crisis."
    ),
    "11.16": (
        "An annual cyber drill exercise must be conducted to test the effectiveness of the CIRP including the "
        "out-of-band communication methods, based on various current and emerging threat scenarios (such as social "
        "engineering), with the involvement of key stakeholders including members of the board, senior management and "
        "relevant third party service providers. Results must be reported to the board in a timely manner, and the "
        "out-of-band communication methods must also be tested regularly as part of the drills. Test scenarios must "
        "include scenarios designed to test: (a) the effectiveness of escalation, internal and external communication "
        "and decision-making processes corresponding to different impact levels of a cyber incident; and (b) the "
        "readiness and effectiveness of CERT and relevant third party service providers in supporting the recovery "
        "process."
    ),
    "11.17": (
        "Loss provision arrangements must be reviewed to ensure their adequacy to cover cyber incidents based on "
        "scenario analysis of extreme adverse events. Where cyber insurance is adopted to mitigate impact: (a) the "
        "scope of the policy must adequately cover the information security events and types of liability to which "
        "the institution is exposed; (b) the terms and conditions in relation to warranties, attestations or "
        "responsibilities of the institution must be understood and reflected in crisis response policies and "
        "procedures as appropriate, and any changes to IT services and control measures must not result in unintended "
        "exclusions of cover; and (c) obligations imposed by the policy (such as appointment of experts and accepting "
        "their recommendations during a cyber incident) must not impair the ability to act in the best interest of "
        "the institution and its customers. Any conflict of interest arising from the insurer's objective to minimise "
        "the cost of its liability must be anticipated and adequately managed."
    ),
    "11.18": (
        "Cyber incidents must be notified to the Bank in adherence to the Bank's policy documents on Operational Risk "
        "Reporting - Part C, Business Continuity Management - Part C, Merchant Acquiring Services - paragraphs 19.25 "
        "to 19.26, and any other relevant policy documents specified by the Bank."
    ),
    "11.19": (
        "Subject to applicable data protection laws, cyber threat intelligence information must be shared with the "
        "industry on a timely basis via the relevant sharing platforms developed by the Bank, the industry or law "
        "enforcement agencies. Resources must also be allocated to participate in any industry-wide initiatives aimed "
        "at improving collective threat intelligence capabilities."
    ),
    "11.20": (
        "Close collaboration and cooperation with relevant stakeholders and authorities must be maintained in "
        "combating cyber threats."
    ),
    # Section 12: Digital Services
    "12.1": (
        "Securing digital services is an integral part of risk management. The CRF must be expanded to implement "
        "robust technology security controls in providing digital services which assure: (a) adoption and regular "
        "assessment of the minimum-security controls for respective delivery channels to ensure confidentiality and "
        "integrity of customer and counterparty information and transactions (refer to Appendices 2, 3, 4 and 11); "
        "(b) proper authentication of users or devices and authorisation of transactions to mitigate impersonation "
        "and fraud risk (refer to the minimum-security controls in Appendix 3); and (c) strong physical control and "
        "logical control measures."
    ),
    "12.2": (
        "Where the digital services security controls specified under paragraphs 12.1 to 12.9 have not yet been "
        "implemented, the institution must: (a) be ready to provide a documented explanation of how alternative "
        "measures or mitigations achieve equivalent or superior effectiveness; and (b) assume the liability of any "
        "fraud that occurs due to gaps arising from the absence of the specified controls."
    ),
    "12.3": (
        "In line with paragraphs 11.2 and 11.3, the CRF must be enhanced for digital fraud management: (a) expand "
        "the scope of identification of cybersecurity threats and countermeasures to include customers' mobile "
        "devices and access points; (b) adopt layered (defense-in-depth) security controls to protect the digital "
        "service application deployed to customers' mobile devices and the relevant banking data contained in it; "
        "(c) perform continuous surveillance and monitoring to detect any exploitation of the digital service "
        "application deployed to customers' mobile devices and ensure swift upgrade of security controls to mitigate "
        "new vulnerabilities; (d) establish clearly defined and effective incident handling procedures to assist "
        "customers in containing potential damage from a cybersecurity breach involving digital services; (e) "
        "formalise operational arrangements enabling swift coordinated response and rapid upgrade of countermeasures "
        "against advanced fraud tactics where multiple business functions are relied upon; (f) conduct regular senior "
        "management review to ensure the effectiveness of digital fraud management and define thresholds for "
        "escalation of countermeasures considering the actual impact on victims of digital fraud and the emerging "
        "fraud environment; and (g) apprise the board of the outcome of management reviews to preserve public "
        "confidence in the security of digital services and mitigate reputation risk to the industry."
    ),
    "12.4": (
        "Fraud detection capabilities and rules must be updated in a timely manner upon detection of new fraud "
        "modus operandi to prevent fraudulent transactions or account takeover using stolen customer credentials, "
        "supported by appropriate risk analytics to improve the accuracy of fraud detection, including continuous "
        "upgrade of fraud detection capabilities as specified in Appendix 11 on Fraud Detection Standards."
    ),
    "12.5": (
        "Any attendant risk arising from the delivery of digital services must be mitigated, including: (a) adopting "
        "secure communication channels to mitigate phishing risk, with compensating controls adopted when using "
        "communication channels prone to phishing exploits; (b) properly informing all customers in advance of new "
        "controls to ease adoption and minimise inconvenience; and (c) providing practical ways for customers to "
        "verify the authenticity of calls made by the institution or its appointed outsourced service providers."
    ),
    "12.6": (
        "Customers must be empowered to mitigate digital fraud risks where reasonably practical, including offering "
        "customer mechanisms to manage activation and de-activation of payment cards for card-not-present and "
        "overseas transactions. This does not absolve the institution from its liabilities, responsibilities and duty "
        "of care to ensure the security of its digital services."
    ),
    "12.7": (
        "Continuous efforts must be maintained to review and enhance the effectiveness of customer awareness "
        "programmes, ensuring customers understand the risks of digital services fraud. This shall include: (a) "
        "continuous and timely updates of practical information on how to identify potential fraud, including specific "
        "information about new or common modus operandi; (b) clear explanation of new and existing security measures, "
        "such as how to verify genuine e-banking websites and mobile applications; (c) real-time alerts of possible "
        "risks when security measures are absent or have not yet been implemented; and (d) measures to further improve "
        "customer understanding and familiarisation with fraud risks and controls, such as through interactive "
        "simulations of security features."
    ),
    "12.8": (
        "Convenient means must be provided for customers to report, suspend and re-activate their account swiftly in "
        "the event of suspected fraud, where applicable. This requires: (a) offering a secure self-service 'kill "
        "switch' solution; (b) ensuring the contact centre is adequately resourced and operating effectively to "
        "provide prompt and adequate assistance to customers in distress; and (c) restoring customer access to digital "
        "services within a reasonable timeframe upon validation."
    ),
    "12.9": (
        "In addition to effective incident handling procedures, additional measures must be adopted to mitigate risk "
        "to customers arising from any incident involving potential fraud or compromise of customer data: (a) heighten "
        "monitoring of affected customer accounts; (b) notify affected customers and provide them with the necessary "
        "information to apply mitigating measures and reduce the risk of fraud; and (c) revoke and re-issue affected "
        "user credentials or designated payment instruments where there is a potential risk of exploitation due to "
        "compromised data or other fraudulent activity."
    ),
    # --- Section 13: Technology Audits ---
    "13.1": (
        "The scope, frequency and intensity of technology audits must be commensurate with the complexity, "
        "sophistication and criticality of the institution's technology systems and applications."
    ),
    "13.2": (
        "The technology audit plan must be reviewed annually to ensure appropriate frequency and coverage of: "
        "critical technology services; third party service providers; material external system interfaces; delayed "
        "or prematurely terminated critical technology projects; and post-implementation review of new or material "
        "enhancements to technology services."
    ),
    "13.3": (
        "The internal audit function must have dedicated technology audit resources with specialised competencies "
        "and professional certification. These resources must be adequately conversant with the evolving "
        "sophistication of the institution's technology systems and delivery channels, and possess sound knowledge "
        "of the areas they audit."
    ),
    "13.4": (
        "Technology audit resources may be enlisted to advise on compliance and adequacy of control processes during "
        "the planning and development phases of new major products, systems, third party service provider adoption or "
        "technology operations. Where auditors take on such an advisory or consulting role, they must carefully "
        "consider whether it could materially impair their independence or objectivity when performing "
        "post-implementation reviews of the same products, systems and operations."
    ),
    # --- Section 14: External Party Assurance ---
    "14.1": (
        "A technically competent external service provider must be appointed to conduct a production data centre "
        "resilience and risk assessment (DCRA), covering all major risks and determining the current resilience level "
        "of the production data centre. The DCRA must be performed at least once every three years, or upon a "
        "material change in data centre infrastructure, whichever is earlier, and must at minimum verify adherence to "
        "the requirements in paragraphs 10.24 to 10.28. For data centres operated by third party service providers, "
        "reliance on independent third party assurance reports is permitted only where consistent with the "
        "institution's risk appetite and tolerance and where the assurance covers similar risks and meets this "
        "paragraph's DCRA requirements. The designated board-level committee (per paragraph 8.3) must deliberate the "
        "assessment outcome."
    ),
    "14.2": (
        "A technically competent external service provider must be appointed to carry out regular network resilience "
        "and risk assessments (NRA), with proportionate controls set in line with the institution's risk appetite. "
        "The NRA must be conducted at least once every three years, or whenever there is a material change in network "
        "design, whichever is earlier; it must consider all major risks, determine the current resilience level and "
        "assess adherence to the requirements in paragraphs 10.36 to 10.43. The designated board-level committee (per "
        "paragraph 8.3) must deliberate the assessment outcome."
    ),
    # --- Section 15: Security Awareness and Education ---
    "15.1": (
        "Adequate and regular technology and cybersecurity awareness education must be provided to all staff for their "
        "respective roles, with programme effectiveness measured. The education must be delivered at least annually "
        "and reflect the evolving cyber threat landscape and emerging risks. Where appropriate, third party service "
        "providers must be included in relevant training as outlined in paragraph 10.48(i)."
    ),
    "15.2": (
        "Staff involved in technology operations, cybersecurity and risk management must receive adequate and "
        "continuous training to ensure they are competent and suitably certified to perform their roles and "
        "responsibilities effectively."
    ),
    "15.3": (
        "Board members must receive regular training and information on technology developments so the board can "
        "effectively discharge its oversight role."
    ),
    # --- Section 16: Notification for Technology-Related Applications ---
    "16.1": (
        "The Bank must be notified in accordance with paragraphs 16.2 to 16.7 prior to introducing new digital "
        "services or enhancing existing digital services."
    ),
    "16.2": (
        "For a first-time offering of digital services, the institution must undertake the measures specified under "
        "paragraph 16.4 and submit a notification to the Bank containing: (a) an assessment of identified risks and "
        "strategies to manage them, including specific accountabilities, policies and controls; (b) security "
        "arrangements and controls; (c) significant terms and conditions; (d) a client charter; (e) a privacy policy "
        "statement; and (f) any finalised outsourcing or website link arrangements, strategic alliances or "
        "partnerships with third parties."
    ),
    "16.3": (
        "Enhancements to existing digital services that meet the criteria in Appendix 6 are subject to a simplified "
        "notification requirement: submit to the Bank (a) a description of the enhancements to the existing "
        "technologies, and (b) a risk assessment of the proposed enhancements, including impact and measures to "
        "mitigate identified risks."
    ),
    "16.4": (
        "For enhancements not subject to the simplified notification under paragraph 16.3, the following measures "
        "are required prior to notifying the Bank: (a) engage an independent external party to provide assurance "
        "that technology risks and security controls associated with the digital services or any material enhancement "
        "have been addressed, in the format set out in Part A of Appendix 7; and (b) obtain a confirmation from the "
        "CISO, a senior management officer, or the chairman of the board or the designated board-level committee "
        "(per paragraph 8.3) of the institution's readiness to provide the digital services or implement the material "
        "enhancement, in the format set out in Part B of Appendix 7."
    ),
    "16.5": (
        "The independent external party providing the assurance must be competent and have a good track record. The "
        "assurance must address the matters covered in, and comply with, Parts C and D of Appendix 7."
    ),
    "16.6": (
        "Relevant documents must be provided for the Bank's review when required by the Bank."
    ),
    "16.7": (
        "Digital services may be offered, or enhancements implemented, immediately upon submission of the "
        "notification under paragraph 16.1 and compliance with paragraphs 16.2 to 16.6."
    ),
    # --- Section 17: Consultation and Notification related to Cloud Services and Emerging Technologies ---
    "17.1": (
        "The Bank must be consulted prior to the first-time adoption of a public cloud or emerging technology for "
        "critical systems, demonstrating that specific associated risks have been adequately considered and addressed "
        "to the Bank's satisfaction. Before consulting, the institution shall: (a) conduct a comprehensive risk "
        "assessment of the proposed adoption, including possible impact and mitigation measures -- for public cloud "
        "following the risk outlined in paragraph 10.50 and Appendix 10, and for emerging technology following the "
        "guideline in Appendix 9 -- using the Risk Assessment Report format in Part A of Appendix 7; (b) provide a "
        "confirmation from the CISO, senior management officer, or the chairman of the board or designated "
        "board-level committee (per paragraph 8.3) of readiness to adopt, in the format of Part B of Appendix 7; and "
        "(c) perform a third party pre-implementation review encompassing the areas in Appendix 10 (public cloud) or "
        "Appendix 9 (emerging technology), and Part C of Appendix 7 for higher-risk services such as those involving "
        "processing or storage of customer information or cross-border data transmission."
    ),
    "17.2": (
        "Any subsequent adoption of a public cloud or emerging technology for critical systems requires notification "
        "to the Bank with updates to all information required under paragraph 17.1, subject to demonstrated "
        "compliance that the institution: (a) consulted the Bank for the first-time adoption per paragraph 17.1 with "
        "no concerns raised; (b) enhanced its technology risk management framework to manage cloud or emerging "
        "technology risks; (c) established independent assurance over that framework; and (d) provided assurance to "
        "the Bank that incident response plans are sufficient for adverse or unexpected events."
    ),
    "17.3": (
        "For the avoidance of doubt, notification under paragraph 17.2 is not required for enhancements to existing "
        "cloud or emerging technology adoption that do not materially alter the prior assessments and representations "
        "made to the Bank."
    ),
    "17.4": (
        "The Bank may at its discretion direct an institution to consult under paragraph 17.1, notify under "
        "paragraph 17.2, or observe the guidance in Appendix 9 or 10 -- including explaining any deviations, even for "
        "non-critical systems or where the pre-requisites of paragraphs 17.1 or 17.2 have not been met. The "
        "institution must comply with such a directive promptly and to the Bank's satisfaction."
    ),
    "17.5": (
        "The roadmap for adopting cloud services or emerging technology (for both critical and non-critical systems) "
        "must be included in the annual outsourcing plan submitted to the Bank per the Outsourcing policy document or "
        "IT Profile reporting requirements. The risk assessment outlined in paragraph 10.50 (cloud services) or "
        "Appendix 9 (emerging technology) must also be documented and made available for the Bank's review upon "
        "request."
    ),
    # --- Section 18: Assessment and Gap Analysis ---
    "18.1": (
        "A gap analysis of existing technology risk management practices against this policy document must be "
        "performed, highlighting key implementation gaps, with an action plan containing a clear timeline and key "
        "milestones to address them. The gap analysis and action plan must be submitted to the Bank no later than 90 "
        "days after the issuance date of this policy document. Institutions that previously submitted under the "
        "equivalent provision of the prior version must maintain continuous compliance by identifying new gaps "
        "against the enhanced or revised requirements and taking necessary steps to address them; the updated annual "
        "assessment of compliance levels must be made available to the Bank upon request."
    ),
    "18.2": (
        "The self-assessment, gap analysis and action plan under paragraph 18.1 must be submitted to Jabatan "
        "Penyeliaan Konglomerat Kewangan, Jabatan Penyeliaan Perbankan, Jabatan Penyeliaan Insurans dan Takaful or "
        "Jabatan Pemantauan Perkhidmatan Pembayaran, as applicable."
    ),
    # --- END ---
}


def validate(clause_ids, types):
    """Cross-check this module against parser output (clause IDs and S/G types).

    clause_ids: iterable of clause ID strings from the parser.
    types: mapping of clause ID -> "S"/"G" from the parser.
    Returns a list of problem strings (empty when everything matches).
    """
    problems = []
    ids = set(clause_ids)
    missing = sorted(ids - set(SUMMARIES), key=_sort_key)
    extra = sorted(set(SUMMARIES) - ids, key=_sort_key)
    if missing:
        problems.append(f"missing summaries for: {', '.join(missing)}")
    if extra:
        problems.append(f"summaries without matching clause: {', '.join(extra)}")
    for cid in sorted(ids & set(SUMMARIES), key=_sort_key):
        expected = "G" if cid in G_CLAUSES else "S"
        actual = types.get(cid)
        if actual != expected:
            problems.append(f"{cid}: type mismatch (parser={actual}, expected={expected})")
    for sec, count in SECTION_COUNTS.items():
        n = sum(1 for cid in ids if cid.startswith(f"{sec}."))
        if n != count:
            problems.append(f"section {sec}: parser has {n} clauses, expected {count}")
    return problems


def _sort_key(cid):
    a, b = cid.split(".")
    return (int(a), int(b))
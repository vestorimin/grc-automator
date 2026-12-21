"""Independent, practitioner-written descriptions for ISO/IEC 27001:2022 Annex A controls.

Control IDs and short titles in iso_ids.json were verified against the standard's
structure (93 controls: A.5 x37, A.6 x8, A.7 x14, A.8 x34). Descriptions below are
original work of this project — no verbatim ISO text is reproduced. They are written
for gap-analysis and control-mapping use: what the control requires an organisation
to do in practice.
"""

DESC_A5 = {
    "A.5.1": "Define, maintain and review a policy set for information security; approved by management, communicated to personnel and relevant interested parties, and aligned with the ISMS scope.",
    "A.5.2": "Determine and document information security roles and responsibilities across the organisation so accountabilities are explicit.",
    "A.5.3": "Separate conflicting functions and responsibilities so that the opportunity for unauthorised or erroneous acts is reduced.",
    "A.5.4": "Require management to provide leadership, sponsorship and active support for information security throughout the organisation.",
    "A.5.5": "Maintain appropriate and timely contact with relevant authorities as required by law, regulation or contract.",
    "A.5.6": "Keep contacts with other specialist security organisations, forums and groups to share threat and best-practice information.",
    "A.5.7": "Collect and analyse threat intelligence relevant to the organisation and its information security risks.",
    "A.5.8": "Integrate information security into project management so security is considered across every project lifecycle stage.",
    "A.5.9": "Identify and maintain an inventory of information and other associated assets, with owners assigned.",
    "A.5.10": "Establish and enforce rules for the acceptable use of information and assets, including handling procedures.",
    "A.5.11": "Define and execute a process for personnel and external parties to return organisation assets on termination or role change.",
    "A.5.12": "Classify information and associated assets according to security needs, value and legal requirements.",
    "A.5.13": "Label information and associated assets in accordance with the classification scheme and awareness requirements.",
    "A.5.14": "Transfer information, assets, IP or software internally, externally and per business partners in a manner that protects it lawfully and compliantly.",
    "A.5.15": "Define and implement physical and logical access control rules based on business and information security requirements.",
    "A.5.16": "Manage the identity lifecycle — each distinct identity uniquely attributed to a person or system, with attributes maintained.",
    "A.5.17": "Allocate and manage authentication information (credentials) to users, issuing and maintaining them securely.",
    "A.5.18": "Grant, review, modify and remove access rights in line with access control policy, provisioning per role changes.",
    "A.5.19": "Address information security risks associated with the use of supplier products or services within the ISMS.",
    "A.5.20": "Establish and document information security requirements and responsibilities in agreements with suppliers who may access organisational information.",
    "A.5.21": "Manage information security risks within the ICT supply chain, including how providers manage their own supply chains.",
    "A.5.22": "Regularly review, monitor and independently verify supplier service delivery, and manage changes in supplier practices.",
    "A.5.23": "Establish processes for acquisition, use, management and exit from cloud services that maintain security requirements, availability and continuity.",
    "A.5.24": "Define incident management processes, roles and communication plans so detection, reporting and escalation are consistent and effective.",
    "A.5.25": "Assess information security events and decide on responses, including whether an event should be classified as an incident.",
    "A.5.26": "Respond to incidents per documented procedures — contain, analyse and remove causes, learning from each response.",
    "A.5.27": "Draw lessons from incidents and implement improvements to reduce the likelihood or impact of future incidents.",
    "A.5.28": "Identify, collect, preserve and acquire evidence per procedures and legal requirements so it remains suitable as evidential matter.",
    "A.5.29": "Address information security within business continuity arrangements so controls are maintained at an appropriate level during disruption.",
    "A.5.30": "Determine ICT readiness and implement plans to maintain availability of information processing facilities during severe disruption.",
    "A.5.31": "Identify, document and maintain legal, statutory, regulatory and contractual requirements relevant to information security, ensuring obligations are met.",
    "A.5.32": "Implement procedures to protect intellectual property rights, including properly licensing software where required.",
    "A.5.33": "Protect records from loss, destruction, falsification and unauthorised access or release, per retention, disposition and legal requirements.",
    "A.5.34": "Identify and meet requirements for the protection of personally identifiable information per privacy obligations and mechanisms.",
    "A.5.35": "Conduct independent reviews of the information security approach and management system at planned intervals or upon significant change.",
    "A.5.36": "Review implementation and operation of information security so policies, rules and standards are demonstrably followed.",
    "A.5.37": "Identify, document and maintain operating procedures for processes and systems needed for information security, supporting consistent operation.",
}

DESC_A6 = {
    "A.6.1": "Perform background verification checks on candidates and personnel with access to processing facilities or sensitive information, proportionate to legal requirements and risk.",
    "A.6.2": "Employment terms and conditions explicitly state that employees and contractors should fulfil their information security responsibilities.",
    "A.6.3": "Provide appropriate information security awareness, education and training — including role-specific training — updated at planned intervals.",
    "A.6.4": "Apply a formal disciplinary process against personnel who have committed an information security breach or acted insecurely.",
    "A.6.5": "Define responsibilities and activities that remain appropriate after employment or contract terminates or changes, including access removal.",
    "A.6.6": "Require contractual agreements reflecting confidentiality and non-disclosure obligations relevant to the role, per legal, regulatory and risk requirements.",
    "A.6.7": "Support secure remote working with policies, procedures and access standards that protect information accessed off organisation premises.",
    "A.6.8": "Provide simple, easy-access means for personnel to report observed or suspected information security events through defined channels.",
}

DESC_A7 = {
    "A.7.1": "Define and use secure area perimeters securing automated processing facilities and supporting infrastructure, with appropriate physical barriers.",
    "A.7.2": "Secure entry points to facilities — authorise and control physical access, record entries, and verify visitors before granting entry.",
    "A.7.3": "Protect offices, rooms and facilities against unauthorised physical access, damage and interference; design and apply security per area type.",
    "A.7.4": "Monitor premises continuously or through regular checks so unauthorised physical access attempts are detected and recorded.",
    "A.7.5": "Protect facilities and equipment against fire, water, earthquakes, explosion, smoke, chemicals and other environmental threats; select suitable prevention, detection and correction measures.",
    "A.7.6": "Define secure areas for work and apply additional physical access rules — authorisation, supervision and entry logging — within those areas.",
    "A.7.7": "Enforce clear-desk and clear-screen rules so unattended information and equipment are not left unprotected in accessible areas.",
    "A.7.8": "Site and protect equipment against environmental hazards, unauthorised access and interference; position equipment to reduce risk and enable monitoring.",
    "A.7.9": "Apply controls to assets off organisation premises (remote work, travel, third-party locations) so information remains protected wherever it is used.",
    "A.7.10": "Manage storage media through its lifecycle — classification, authorised use, physical handling, transport and sanitisation before disposal or re-use.",
    "A.7.11": "Ensure power and utility services are available and protected (UPS, generators, cabling protection) to sustain information processing availability.",
    "A.7.12": "Protect cables carrying power and data from interception, interference or damage — routed and physically safeguarded appropriately.",
    "A.7.13": "Maintain equipment per manufacturer specifications to prevent failure or misuse; third-party maintenance is authorised, supervised and recorded.",
    "A.7.14": "Verify that data on media is removed so it cannot be recovered before disposal or re-use of equipment, per agreed sanitisation methods.",
}

DESC_A8 = {
    "A.8.1": "Protect user end-point devices (desktops, laptops, mobile, servers) from threats through acceptable use rules, malware protection and access controls.",
    "A.8.2": "Restrict and manage privileged access rights — allocate, authorise, record and review special-access entitlements, including emergency access.",
    "A.8.3": "Restrict access to information and operational systems per the access control policy; enforce least privilege on networks, services and applications.",
    "A.8.4": "Manage access to source code, algorithmic files and development tools — read/write authorisation restricted, changes controlled and logged.",
    "A.8.5": "Implement secure authentication — verify user, service and device identities with proportionate mechanisms (including multi-factor where risk requires).",
    "A.8.6": "Monitor resource usage and project capacity to meet agreed objectives; plan for predicted failures and load requirements.",
    "A.8.7": "Protect against malware through user education, scanning, automated protection, patching of vulnerabilities and complementary defences.",
    "A.8.8": "Obtain information about technical vulnerabilities promptly, assess exposure, prioritise remediation per risk, and apply countermeasures in time.",
    "A.8.9": "Define, document, implement, monitor and review secure configurations (build standards) for hardware, software and services.",
    "A.8.10": "Delete information and data in information systems, media and supporting infrastructure when no longer required, per retention policy.",
    "A.8.11": "Apply data-masking techniques to selected data (e.g., pseudonymisation, anonymisation) so sensitive identifiers are not exposed unnecessarily.",
    "A.8.12": "Identify, classify and handle data flows; deploy measures preventing unauthorised exposure or exfiltration of sensitive information.",
    "A.8.13": "Create and maintain backups of information at defined frequency, test restoration, store per retention requirements with appropriate protection.",
    "A.8.14": "Make information processing facilities redundant to meet availability requirements — component resilience, load balancing, failover arrangements.",
    "A.8.15": "Record events and logs of activities, exceptions, faults and security events; protect logs from tampering and retain per requirements.",
    "A.8.16": "Monitor anomalous behaviour and deviations across networks, systems and applications; review monitoring results to detect incidents.",
    "A.8.17": "Synchronise all relevant system clocks to a single trusted time source so logs, forensic timelines and controls remain consistent.",
    "A.8.18": "Restrict the use and application of privileged utility programs that can override system and application security controls; log their use.",
    "A.8.19": "Control software installed on operational systems — only authorised software, verified before installation, changes controlled.",
    "A.8.20": "Secure networks and network devices to protect information in transit — segregation, protection gates, wireless safeguards, monitoring.",
    "A.8.21": "Protect network services and supporting infrastructure from threats; identify users, devices and services and restrict access per policy.",
    "A.8.22": "Design and implement secure network segregation — group services and systems by security requirements, isolate via trusted boundaries.",
    "A.8.23": "Filter web URLs accessed by users to protect against malicious content and enforce acceptable-use policies for browsing.",
    "A.8.24": "Use cryptography to protect the confidentiality, integrity and authenticity of information — key management, algorithms and lifecycle per policy.",
    "A.8.25": "Apply a secure development life cycle with defined security stages, methods and touchpoints across the software development process.",
    "A.8.26": "Define application security requirements in development projects — identify objectives, embed security requirements and acceptance criteria.",
    "A.8.27": "Build secure system architectures using principled engineering — hardened components, least privilege, defence in depth, attack surfaces minimised.",
    "A.8.28": "Apply secure coding principles to software development — safe languages/libraries, peer review, vulnerability checks per standards.",
    "A.8.29": "Perform security testing during development and acceptance — test against requirements, use appropriate techniques, remediate findings.",
    "A.8.30": "Direct, monitor and review outsourced software development so security requirements, deliverables and supplier performance are controlled.",
    "A.8.31": "Separate development, testing and production environments — restrict access, protect live data used in test, control movement between environments.",
    "A.8.32": "Manage changes to information processing facilities and assets — record objectives, risks, required tests, approvals, back-out plans and verification.",
    "A.8.33": "Protect test information — select appropriate data, protect it where production data is used for testing, restrict access accordingly.",
    "A.8.34": "Protect information systems during audit testing so tests do not compromise live environments, data integrity or availability.",
}

THEMES = {
    "A.5": {"name": "Organizational", "description": "Controls governing how information security is directed across the organisation: policy, roles, supplier relationships, incident management and compliance."},
    "A.6": {"name": "People", "description": "Controls covering the human dimension — screening, terms of employment, awareness, discipline and responsibilities through the employment lifecycle."},
    "A.7": {"name": "Physical", "description": "Controls securing physical locations, entry points, equipment and supporting utilities against unauthorised access, damage and interference."},
    "A.8": {"name": "Technological", "description": "Controls securing technology — endpoints, identity, cryptography, logging, network security and the software development life cycle."},
}

DESCRIPTIONS = {**DESC_A5, **DESC_A6, **DESC_A7, **DESC_A8}
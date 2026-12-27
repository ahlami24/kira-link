# KiraLink — Software Requirements Specification (SRS)

**Document version:** 1.4
**Status:** Agreed development baseline with town-specific fee/language defaults and per-listing contact access
**Project:** KiraLink rental marketplace
**Initial market:** Shashamane, Ethiopia
**Primary platform:** Responsive website
**Date:** 22 December 2026

---

## Document control

| Item | Description |
|---|---|
| Document owner | KiraLink project |
| Version | 1.4 |
| Status | Agreed development baseline with per-listing contact purchases |
| Change policy | Changes after this baseline must be recorded and versioned |
| Intended audience | Product owner, developers, testers, administrators, and future maintainers |

Version 1.4 preserves the Version 1.3 baseline and clarifies the MVP contact-access purchase model: each purchase applies to one specific listing, and a different listing requires a separate purchase. Multi-listing contact packages and contact slots are not part of the MVP. The contact-access duration begins when payment is confirmed. The existing town → neighborhood → area hierarchy, town-specific listing-fee overrides, and town primary-language setting remain unchanged. Initial prices and durations are configurable defaults, not permanent commercial terms.

## 1. Introduction

### 1.1 Purpose

KiraLink is a hyperlocal rental marketplace intended to make it easier for people to find rental properties and for property owners or other advertisers to reach potential tenants. The first launch will focus on Shashamane, Ethiopia.

This SRS defines the agreed scope, users, functional requirements, business rules, quality requirements, and acceptance criteria. It is the baseline for database design, API development, frontend implementation, testing, and deployment.

### 1.2 Problem statement

People looking for rental properties often depend on personal networks, brokers, social media posts, and physically visiting locations. Information can be scattered, incomplete, outdated, or difficult to compare. Property advertisers also need a simple way to publish their properties and reach interested people.

KiraLink will provide a locally focused online catalogue where visitors can browse available properties, compare key information, and purchase time-limited access to selected advertiser contact details.

### 1.3 Objectives

KiraLink shall:

1. Provide a simple, mobile-friendly way to discover rental properties in the initial target market.
2. Allow an account holder to advertise multiple independent properties.
3. Allow visitors to browse and search without registering.
4. Protect advertiser contact details behind a paid, listing-specific contact-access purchase.
5. Support locally appropriate payment methods with manual verification in the MVP.
6. Allow administrators to manage property types, listing fees, contact-access prices and durations, promotion prices, and other commercial settings without code changes.
7. Keep listing availability and rental history reasonably current.
8. Support Afaan Oromoo, Amharic, and English interfaces.
9. Provide moderation, reporting, audit history, and controls against misleading listings and payment abuse.
10. Establish a maintainable foundation that can expand beyond Shashamane.

### 1.4 Definitions

| Term | Meaning |
|---|---|
| Visitor | A person browsing public listings without signing in |
| User | A registered account holder; the same account can browse, rent, and advertise |
| Advertiser | A user who submits one or more property listings |
| Listing | One advertisement for one specific rentable property |
| Property type | An admin-managed type such as room, apartment, shop, or wedding hall |
| Listing fee | The configurable fee required to publish a listing |
| Contact-access purchase | A paid purchase that grants access to the advertiser contact details for one specific listing for a defined period |
| Promotion | An optional paid visibility product for a listing |
| Contact access | The time-limited right to view the advertiser contact details for the one listing purchased |
| Recently Rented | A public area showing listings that advertisers have marked as rented |
| Admin | A privileged user who manages configuration, payments, moderation, and operations |
| Listing validity | The period a published listing remains eligible to appear as available |
| Rental period | The unit in which the property itself is offered, such as hourly, daily, weekly, monthly, or yearly |

---

## 2. Scope

### 2.1 In scope for the initial release

- Responsive website; no native Android or iOS application in the MVP.
- Public property browsing, search, filtering, and listing detail pages.
- User registration, login, and account management.
- One account that can both search for properties and advertise properties.
- Multiple independent listings per advertiser account.
- Residential, commercial, event-space, and other configurable rentable property types.
- Common listing information plus property-type-specific dynamic fields.
- Listing submission, moderation, publication, editing, availability updates, expiry, renewal, and reactivation.
- Configurable listing fees and validity periods.
- Manual payment submission and administrator verification.
- Configurable per-listing contact-access pricing and controlled contact disclosure.
- Optional configurable promotions.
- Listing reports, moderation, and audit history.
- Afaan Oromoo, Amharic, and English interface localization.
- Admin dashboard and configurable reference data.
- Security, testing, monitoring, backup, and deployment foundations.

### 2.2 Explicitly out of scope for the initial release

- Native mobile applications.
- In-platform property booking, reservation, calendar, or availability-slot management.
- Booking deposits, booking commissions, or per-rental commissions.
- Automated payment-provider integrations and automatic webhook confirmation.
- Real-time synchronization with owners' phone calls, walk-ins, WhatsApp, or third-party calendars.
- Microservices architecture.
- Redis, Celery, Elasticsearch, and Kubernetes at launch.
- Expansion to many Ethiopian towns before the initial market is validated.
- Full property-management or tenant-management software.

### 2.3 Event spaces and booking boundary

Event spaces such as wedding halls, conference halls, and meeting halls may be advertised on KiraLink in the same listing-and-contact model as other property types. KiraLink v1 does not manage hall calendars or bookings. An owner may receive inquiries and arrange rentals outside KiraLink. The owner is responsible for keeping the public listing information reasonably current and marking the listing rented or unavailable when appropriate.

If interviews and actual usage later demonstrate demand for event-space booking or calendar management, that functionality may be designed as a separate future product or integrated module. It is not a v1 requirement.

---

## 3. Users and roles

### 3.1 Visitor

A visitor can:

- Browse published available listings.
- Search and filter listings.
- View public listing information and photos.
- View approximate location information and nearby landmarks.
- View the Recently Rented section.
- Register or sign in.
- Report a listing through the supported reporting flow, subject to anti-abuse controls.

A visitor cannot view protected advertiser contact details unless they sign in and purchase valid contact access for that specific listing.

### 3.2 Registered user

A registered user can:

- Browse and search as a visitor.
- Purchase contact access for one selected listing at a time.
- View the advertiser contact details for the purchased listing while its access period is valid.
- Manage their account and preferred interface language.
- Report listings.
- Advertise properties by creating an advertiser profile/capability.
- Own or manage multiple independent listings.

The system shall not require separate tenant and owner accounts. A person may search for a property and advertise another property using the same account.

### 3.3 Advertiser

An advertiser is a registered user who can:

- Create and manage multiple property listings, beginning with drafts.
- Add, replace, reorder, and delete listing photos while a listing is editable.
- Submit complete listings for administrator review.
- Edit draft or rejected listings and resubmit them after making corrections.
- Submit payment evidence for listing fees after approval, as required.
- Edit ordinary listing information without paying a new listing fee, subject to the listing's lifecycle state.
- Update listing availability, including marking a property rented.
- Renew or reactivate a listing under the configured rules.
- Purchase optional promotion packages for eligible listings.
- View listing status, payment status, expiry, and relevant notifications.

Each property is a separate listing with its own fee, photos, lifecycle, availability, validity, and promotion history.

### 3.4 Administrator

An administrator can:

- Manage users and administrator accounts.
- Manage towns, neighborhoods, areas, categories, property types, translations, and dynamic listing fields.
- Configure global and town-specific listing fees, per-listing contact-access pricing, promotion packages, validity periods, limits, and other business settings.
- Set the primary interface language for each town.
- Review listings in the pending-review queue and approve or reject them with a reason.
- Review flagged listing revisions.
- Verify or reject submitted payments.
- Handle reports, complaints, and suspected fraud.
- Suspend accounts or place listings on moderation hold.
- Review audit logs, listing history, payment history, and operational reports.
- Manage payment methods and payment instructions.
- Configure which property types, contact-access plans, and promotion plans are active.

Administrative actions that affect money, access, moderation, or configuration shall be recorded in an audit log.

---

## 4. Functional requirements

Requirements are grouped by capability. Unless otherwise stated, the backend is authoritative for permissions, prices, status transitions, and eligibility.

### 4.1 Accounts and identity

**FR-001 — Registration.** The system shall allow a person to create a user account.

**FR-002 — Phone-first identity.** Phone number shall be the primary login identifier for the MVP. Email may be stored as an optional account field.

**FR-003 — Authentication.** The system shall allow registered users to sign in and sign out securely.

**FR-004 — Password storage.** Passwords shall be stored only as secure password hashes, never as plaintext.

**FR-005 — Account capabilities.** A single user account shall be able to act as both a property advertiser and a property seeker.

**FR-006 — Multiple listings.** A user shall be able to create and manage multiple independent property listings, subject to configured abuse controls.

**FR-007 — Account status.** The system shall support active, suspended, and deleted account states. Suspended accounts shall not be able to create or modify listings or make privileged actions.

**FR-008 — Password recovery.** The MVP shall support an administrator-assisted recovery process if automated SMS/email recovery is not available. Recovery actions must be audited.

**FR-009 — Language preference.** A user shall be able to select a preferred interface language: Afaan Oromoo, Amharic, or English. An explicit user preference shall take precedence over the town's primary language.

**FR-009a — Town primary language.** Each town shall have an administrator-configurable primary interface language selected from the supported languages. When a visitor has not selected or saved a language preference, the interface shall use the primary language of the town currently being browsed, where a town context is available; otherwise, it shall use the platform default language. The town's primary language is a default, not a restriction on the languages users may choose.

### 4.2 Property catalogue and reference data

**FR-010 — Categories.** The system shall support admin-managed property categories, including at least:
- Residential
- Commercial
- Event spaces
- Other rentable property

**FR-011 — Property types.** The initial catalogue shall include types such as:
- Room
- Apartment
- Family house
- Shop
- Office
- Warehouse
- Wedding hall
- Conference hall
- Meeting hall
- Land and other rentable property types as configured by administrators

**FR-012 — Admin-managed types.** Administrators shall be able to add, edit, activate, deactivate, and reorder property types without changing application code.

**FR-013 — Hierarchical locations.** The system shall support admin-managed locations in a three-level hierarchy: town → neighborhood → area. Shashamane shall be the initial configured market. Each neighborhood shall have at least one active area before that neighborhood can be used for new property listings. Administrators may create a neighborhood before adding its areas, but it shall not be selectable for a listing until it has at least one active area. Areas shall belong to exactly one neighborhood, and neighborhoods shall belong to exactly one town. Administrators shall be able to add further towns using this existing hierarchy without requiring a country or region hierarchy.

**FR-014 — Localized labels.** System-managed category, property-type, location, field-label, validation, and interface text shall support Afaan Oromoo, Amharic, and English.

**FR-015 — Rental periods.** Property types shall support one or more rental periods: hourly, daily, weekly, monthly, or yearly. The applicable choices shall be configurable by property type.

**FR-016 — Dynamic property fields.** Administrators shall be able to define additional fields and assign them to one or more property types without code changes. Supported field types shall include text, number, yes/no, and dropdown/select. Fields shall support required/optional status, ordering, and localized labels/options.

**FR-017 — Field validation.** The backend shall validate dynamic field values against the active field definition, including type, required status, and configured limits/options.

### 4.3 Listing creation and management

**FR-018 — Listing creation.** An advertiser shall be able to create and save a listing for one specific property in the `draft` lifecycle state. Creating a listing shall not submit it for review.

**FR-019 — Common fields.** A listing shall support common information including:
- Property type
- Title
- Description
- Rental price
- Rental period/unit
- Town, neighborhood, and area (all required)
- Optional customer-entered landmark or additional location detail
- Approximate location information where supported
- Advertiser contact details
- Photos
- Applicable type-specific fields

**FR-020 — Property-specific fields.** The listing form shall display the dynamic fields configured for the selected property type. Examples include room furnishing and bathroom arrangements; apartment bedrooms, bathrooms, floor, and parking; or hall capacity, parking, catering, sound system, and indoor/outdoor features.

**FR-021 — One listing per property.** Each listing shall represent one specific property. An advertiser who wants to advertise another room, house, shop, hall, or other distinct property shall create a separate listing.

**FR-022 — Listing ownership.** Only the listing owner or an authorized administrator shall be able to manage a listing.

**FR-023 — Listing photos.** A listing shall require at least 2 photos at the time it is submitted for administrator review and allow no more than 5 photos by default. Administrators may change these limits through configuration. Draft creation and saving shall be allowed before the minimum photo count is reached.

**FR-024 — Photo limits and formats.** The default maximum photo size shall be 5 MB per image. Supported formats shall be JPG/JPEG, PNG, and WebP. SVG shall not be accepted.

**FR-025 — Photo management.** Advertisers shall be able to add, replace, reorder, and delete photos subject to the configured limits and moderation rules.

**FR-026 — Description language.** An advertiser shall enter the title and description in one language of their choice, normally the current interface language. The system shall preserve the entered text and shall not require the advertiser to provide translations.

**FR-027 — Language indicator.** The public listing shall indicate the language of the advertiser-provided description when known. The interface language may differ from the description language.

**FR-028 — Contact separation.** Advertiser contact details shall be stored and served separately from public listing content. Public listing responses shall never expose protected phone numbers.

**FR-029 — Contact-paywall protection.** The system shall reject or moderate phone-number-like contact information in public descriptions or other public text fields to reduce bypass of the contact-access model. Photo moderation shall address attempts to place contact details in images.

**FR-030 — Listing submission.** An advertiser shall be able to explicitly submit an editable draft listing for administrator review. Submission shall be a separate action from listing creation and saving. Before accepting submission, the system shall validate all required listing fields and require at least the configured minimum number of photos. A successful submission shall change the lifecycle status from `draft` to `pending_review`.

**FR-031 — Review decision.** An administrator shall be able to review a listing in `pending_review` and approve or reject it. A rejection shall include a reason that is visible to the advertiser. Approval shall move the listing to `approved_unpaid`, subject to the zero-fee publication rule.

**FR-031a — Submission state protection.** While a listing is in `pending_review`, the advertiser shall not be able to change its listing details or photos. The submitted listing shall remain unchanged during review. An administrator shall reject the listing with a reason when advertiser changes are required; the advertiser may then edit the rejected listing and submit it again.

**FR-032 — Payment before publication.** A listing shall not become publicly published until the required listing fee is confirmed, unless the active listing fee is configured as zero.

**FR-033 — Publication start.** Listing validity shall begin when the listing is published after required approval and payment confirmation, not when the draft is created or submitted.

**FR-034 — Editing existing listings.** Ordinary edits to the same property, including rent, description, photos, and ordinary features, shall not require a new listing fee. Advertisers may edit listings in `draft` or `rejected` states. Advertisers shall not edit listing details or photos while a listing is in `pending_review`. Changes to an `approved_unpaid` or `published` listing shall follow the applicable revision and moderation requirements; ordinary edits to the same property shall remain free.

**FR-035 — Revision history.** The system shall retain listing revision history. A normal edit shall be recorded without erasing the previous version.

**FR-036 — Suspicious edits.** Changes that suggest the advertiser is replacing the paid-for property with a different property shall be flagged for administrator review. The last approved listing version shall remain the public version while a flagged revision is pending.

**FR-037 — New property requirement.** Replacing the advertised property with a genuinely different property shall require a new listing and a new listing fee. Administrators shall be able to reject a suspicious edit and offer conversion to a new draft listing.

**FR-038 — Availability control.** An advertiser shall be able to mark their listing as available, rented, or unavailable, subject to valid state transitions.

**FR-039 — Mark as rented.** An advertiser may mark their own published listing as rented without waiting for administrator confirmation. The listing shall be removed from available search results and may appear in Recently Rented.

**FR-040 — Recently Rented.** The system shall display eligible rented listings in a separate public Recently Rented section for a configurable period. The default display period shall be configurable by administrators.

**FR-041 — Rented-listing moderation.** Administrators shall be able to remove or correct a misleading, fraudulent, or otherwise inappropriate Recently Rented entry.

**FR-042 — Reactivation.** If a previously rented property becomes available again, the advertiser may reactivate the listing only under the configured reactivation and validity rules. Reactivation shall require a new confirmed listing payment. Previous listing, payment, and rental history shall be retained.

**FR-043 — Independent listings.** Marking one listing rented, unavailable, expired, or suspended shall not change the status of other listings belonging to the same advertiser.

### 4.4 Public browsing and search

**FR-044 — Anonymous browsing.** Visitors shall be able to browse public listings without registering.

**FR-045 — Search filters.** The system shall support filtering by property type, town, neighborhood, area, minimum rent, maximum rent, and availability.

**FR-046 — Rental period display.** Search results and listing details shall clearly display the rental price and its unit, such as per hour, day, week, month, or year.

**FR-047 — Listing details.** Public listing details shall include available public fields, photos, price, description, town, neighborhood, area, optional customer-entered landmark/additional location detail, and approximate location information.

**FR-048 — Location privacy.** The system shall not publicly reveal the exact house or property location. It may show the selected town, neighborhood, area, customer-entered landmark/additional location detail, and an approximate map location where supported. The optional free-text detail must not be treated as permission to publish an exact house address or precise coordinates. More precise contact/location coordination may occur after contact access is granted.

**FR-049 — Availability filtering.** Available search results shall exclude rented, unavailable, expired, held, rejected, and unpublished listings.

**FR-050 — Recently Rented browsing.** Visitors shall be able to browse the separate Recently Rented section. These entries shall be clearly labelled as rented and shall not appear as available properties.

**FR-051 — Stable listing links.** Public listings shall have stable shareable URLs. Public pages should provide useful link previews when shared through common messaging and social platforms.

### 4.5 Listing fees and configurable business settings

**FR-052 — Global and town-specific listing fees.** Each active property type shall have a configurable global default listing fee plan. Administrators may also configure a town-specific fee plan for a property type. When calculating a new listing fee, the system shall use the active town-specific plan when one exists for the listing's town and property type; otherwise, it shall use the active global plan for that property type.

**FR-053 — Admin fee management.** Administrators shall be able to create, activate, deactivate, and version global and town-specific listing fee plans without code changes. Only one active plan may exist for the same property type and pricing scope at a time. A town-specific plan shall override, not modify, the global plan.

**FR-054 — Initial fee defaults.** Initial example defaults are 100 ETB for a room and 200 ETB for a big house, shop, or office. These are starting values only, not fixed prices. Administrators shall set the actual fee for each property type, including apartments, event spaces, and future types.

**FR-055 — Zero-price support.** The system shall permit a configured price of zero to support launch campaigns, pilots, or free periods.

**FR-056 — Fee snapshot.** When a purchase order is created, the selected plan's scope, amount, currency, version, and relevant terms shall be copied into that order. Later changes to active global or town-specific fee plans shall not change an existing order or a completed purchase.

**FR-057 — Validity configuration.** Administrators shall be able to configure listing validity periods without code changes. The initial default is 30 days.

**FR-058 — Existing listing protection.** Changing the configured listing validity shall affect new publications and future renewals/reactivations according to the applicable rules; it shall not silently rewrite the validity already purchased by an active listing.

**FR-059 — Renewal configuration.** Renewal windows, grace periods, extension lengths, and renewal fees shall be configurable. The initial renewal fee may be zero.

**FR-060 — Configuration audit.** Every administrator change to fees, contact-access terms, promotion terms, validity, limits, or other business settings shall be recorded with the actor, time, old value, new value, and reason where applicable.

### 4.6 Payments

**FR-061 — MVP payment method.** The MVP shall use manual payment verification. The system shall display active payment methods and administrator-configured payment instructions.

**FR-062 — Order creation.** When a user selects a listing fee, purchases contact access for one specific listing, or selects a promotion, the backend shall create an order using the currently active price/plan and store the amount and terms snapshot. A contact-access order shall reference exactly one listing.

**FR-063 — Payment submission.** A user shall be able to submit payment information for an order, including payment method, transaction reference, claimed amount, payer information, and optional supporting evidence.

**FR-064 — Payment evidence.** A submitted screenshot or receipt shall be treated as supporting evidence only. It shall not automatically confirm payment.

**FR-065 — Admin verification.** An administrator shall verify the payment against the actual payment-provider or bank record before confirming it.

**FR-066 — Verified amount.** The administrator shall record the amount actually verified. The system shall prevent confirmation when the verified amount does not match the order amount unless an authorized override is explicitly made with a reason.

**FR-067 — Payment outcomes.** Payment attempts shall support pending, confirmed, and rejected states. Orders shall support awaiting payment, payment submitted, paid, cancelled, expired, and refunded states.

**FR-068 — Rejection reason.** An administrator shall provide a reason when rejecting a payment. A user shall be able to correct and resubmit payment information within the configured payment window and attempt limit.

**FR-069 — Transaction reference uniqueness.** A transaction reference shall be normalized and checked for uniqueness per payment method among non-rejected payment attempts. Rejected references shall not permanently prevent a corrected resubmission.

**FR-070 — Payment window.** Pending orders shall expire after an administrator-configured payment window.

**FR-071 — Duplicate confirmation safety.** Payment confirmation and fulfillment shall be idempotent. Repeating a confirmation action shall not publish a listing twice, grant duplicate contact access for the same purchase, or create duplicate promotions.

**FR-072 — Payment reconciliation.** Administrators shall be able to view and reconcile confirmed payments by method and date.

**FR-073 — Refund record.** Refunds may be processed outside the system in the MVP, but the system shall record refunded status, reason, actor, and relevant audit information.

**FR-074 — Future provider integration.** The architecture shall allow future automated provider integration and payment webhooks without redesigning the core order and fulfillment concepts.

### 4.7 Listing-specific contact access

**FR-075 — Free browsing.** Browsing listings and viewing public property information shall be free.

**FR-076 — Paid contact access.** A signed-in user shall be able to purchase contact access for one selected listing to reveal that listing advertiser’s contact details.

**FR-077 — Per-listing price and duration.** Administrators shall configure the price and access duration for a single-listing contact purchase. The initial access-duration default is 5 days. No multi-listing bundle, contact-slot allowance, or package price is included in the MVP.

**FR-078 — Contact-access configuration.** Administrators shall be able to configure and version the per-listing contact-access price and duration without code changes. Changes shall apply to new orders only and shall not alter existing orders or active access.

**FR-079 — Access start.** The contact-access period shall start only when the related payment is confirmed, not when the order is created or payment is submitted.

**FR-080 — One listing per purchase.** A contact-access order shall identify exactly one listing. Once payment is confirmed, access shall be granted only to that listing; it shall not provide a reusable balance or access to other listings.

**FR-081 — Listing selection before payment.** The user shall select the specific listing before creating the contact-access order. The listing identifier shall be retained in the order snapshot and used during fulfillment.

**FR-082 — Separate purchase for another listing.** Access to one listing shall not grant access to any other listing. A user who wants to view another advertiser’s contact details must create and pay for a separate contact-access order for that listing.

**FR-083 — Duplicate purchase protection.** The system shall prevent duplicate fulfillment for the same confirmed order. If a user already has unexpired access to a listing, the system shall not charge them again merely to retrieve that same listing’s contact details during the existing access period.

**FR-084 — Contact access authorization.** Contact details shall be returned only through a backend service that verifies the signed-in user has unexpired, confirmed access for that exact listing.

**FR-085 — Contact privacy.** Public listing endpoints, search results, public schemas, and unauthenticated requests shall never return protected contact details.

**FR-086 — Access history.** The system shall retain listing-specific contact-purchase and access history after access expires for purchase history, auditing, and dispute handling.

**FR-087 — Listing becomes rented.** If a listing is marked rented after a user has purchased access, the user shall retain access to that listing’s contact details until the purchased access expires, with a clear rented-status notice.

**FR-088 — Unavailable or incorrect listing report.** A user shall be able to report a listing for which they purchased contact access as unavailable or materially incorrect. Once an administrator validates the report, the system shall record the decision and apply the configured refund or other single-listing remedy. The MVP shall not issue reusable contact slots or multi-listing credits.

**FR-089 — Revision reference.** Each contact-access purchase shall record the listing revision that was purchased, so disputes can be investigated against the information shown at purchase time.

### 4.8 Promotions

**FR-090 — Optional promotion.** The system shall support optional paid promotion packages for eligible listings.

**FR-091 — Promotion configuration.** Administrators shall manage promotion prices, durations, labels, and active status without code changes.

**FR-092 — Promotion duration.** Promotion duration shall be stored as a purchased snapshot. Example durations such as one day or seven days are starting ideas only; administrators may change them.

**FR-093 — Promotion fulfillment.** A promotion shall begin only after payment confirmation and shall expire automatically at its purchased end time.

**FR-094 — Promotion eligibility.** Only eligible published listings may receive an active promotion. A listing that is rented, expired, suspended, or otherwise hidden shall not be presented as an available promoted listing.

### 4.9 Listing reports and moderation

**FR-095 — Report reasons.** Users shall be able to report a listing for reasons including rented, wrong information, wrong contact, suspected scam, or other.

**FR-096 — Report handling.** Administrators shall be able to review, resolve, or dismiss reports and record an explanation.

**FR-097 — Moderation hold.** Administrators shall be able to place a listing or account on hold when necessary. Held listings shall not appear in available search results.

**FR-098 — Advertiser responsibility.** Advertisers are responsible for providing accurate information and having a legitimate basis to advertise the property.

**FR-099 — No mandatory ownership-document burden.** The MVP shall not require every advertiser to upload ownership documents or authorization documents as a condition of listing. The system shall provide reporting and administrator investigation tools to address suspected fraud or misleading advertisements.

**FR-100 — Fraud response.** Administrators shall be able to investigate reports, suspend fraudulent advertisers, hold or remove misleading listings, and preserve relevant history.

### 4.10 Notifications and administration

**FR-101 — In-app notifications.** The system shall provide notifications for important events such as listing approval/rejection, payment confirmation/rejection, expiry reminders, listing expiry, report outcomes, and relevant moderation decisions.

**FR-102 — Expiry reminders.** The system shall support configurable reminders before listing expiry. At least one practical notification channel beyond an in-app dashboard should be selected before public launch.

**FR-103 — Notification deduplication.** Repeated background processing shall not create duplicate notifications for the same event and recipient.

**FR-104 — Admin dashboard.** Administrators shall have views for pending listings, flagged edits, payment verification, reports, users, configuration, and relevant activity.

**FR-105 — Admin two-factor authentication.** Administrator accounts shall require TOTP-based two-factor authentication.

**FR-106 — Audit history.** Administrative payment, moderation, suspension, and configuration actions shall be auditable and not silently editable or deletable through normal application functions.

---

## 5. Business rules

**BR-001 — One account, multiple capabilities.** A registered user may both seek and advertise rental properties.

**BR-002 — One listing represents one property.** Each genuinely distinct property requires its own listing.

**BR-003 — Independent, location-aware listing charges.** Each new property listing is charged according to the active fee plan for its property type and town. The active town-specific plan takes precedence over the global default; if no town-specific plan exists, the global default applies. One owner's other listings do not share or inherit that fee. The user's own residence or account location does not determine the listing fee.

**BR-004 — Free ordinary edits.** Editing ordinary information for the same property does not require a new listing fee. A genuinely different property requires a new listing and payment.

**BR-005 — Configurable business values.** Prices, contact-access duration, validity periods, renewal windows, promotion durations, photo limits, and other business settings are administrator-controlled data, not hardcoded business constants.

**BR-006 — Purchase snapshot.** The price and terms shown to a user are locked when the order is created. Later administrator changes apply to future orders, not existing orders or completed purchases.

**BR-007 — Approval and payment.** A listing becomes published only after it has been submitted and approved and the required listing payment is confirmed, unless its configured fee is zero. Submission alone never publishes a listing.

**BR-008 — Validity starts at publication.** The listing validity clock starts when the listing is published, not when it is drafted, submitted, or awaiting review.

**BR-009 — Separate state dimensions.** Listing lifecycle and rental availability are separate concepts. Lifecycle describes moderation/publication/expiry; availability describes available, rented, or unavailable.

**BR-010 — Public availability rule.** A listing appears in available search only when it is published, not held, marked available, and its expiry time is in the future.

**BR-011 — Rented transition.** An advertiser may mark their own listing rented. This removes it from available search and makes it eligible for Recently Rented display.

**BR-012 — Recently Rented period.** The time a rented listing remains in Recently Rented is configurable by an administrator. It is not an available listing during that period.

**BR-013 — Reactivation requires payment.** If a rented property becomes available again, reactivation requires a new confirmed listing payment. Historical listing and rental records remain preserved.

**BR-014 — No booking commission.** KiraLink v1 charges configured listing fees, per-listing contact-access fees, and optional promotion fees. It does not charge a commission per rental or manage booking transactions.

**BR-015 — Contact-access clock.** Contact access starts at payment confirmation, not order creation or payment submission.

**BR-016 — One listing per contact purchase.** Each contact-access purchase applies to exactly one listing. A different listing requires a separate purchase. The MVP has no multi-listing packages, reusable contact slots, or shared contact balance.

**BR-017 — No duplicate charge during active access.** A user with active contact access to a listing may retrieve that listing’s contact details again without creating another purchase during the existing access period.

**BR-018 — Protected contact information.** Contact details are disclosed only after confirmed, unexpired access for that exact listing. They must not leak through public APIs, search responses, logs, or public page metadata.

**BR-019 — Already-purchased rented listing.** If a listing becomes rented after a user purchases contact access, the contact remains accessible until that purchase’s access period expires, with a rented notice.

**BR-020 — Validated listing complaint.** If an administrator validates that a purchased listing was unavailable or materially wrong, the administrator records the decision and applies the configured single-listing remedy. The MVP does not issue replacement contact slots or reusable multi-listing credits.

**BR-021 — Manual payment verification.** A screenshot or user-submitted reference is not sufficient by itself. An administrator must verify the actual transaction record.

**BR-022 — Idempotent fulfillment.** One confirmed order may produce its intended benefit only once, even if the confirmation action is retried.

**BR-023 — Rejected reference reuse.** A rejected payment reference must not permanently block a corrected submission. Reference uniqueness is scoped to payment method and non-rejected records.

**BR-024 — No forced owner verification documents.** Ownership/authorization documents are not mandatory for every advertiser in the MVP. Reports and investigation are the main initial controls.

**BR-025 — Event-space boundary.** Event halls are advertised and contacted through listings. No calendar, reservation, booking, or commission functionality is included in v1.

**BR-026 — User-entered language.** Advertisers provide their own title and description in one language. KiraLink localizes its system-managed interface, not the advertiser's free text.

**BR-027 — Local time.** Store timestamps in UTC. Display dates and times using the Africa/Addis_Ababa time zone. The interface may later support Ethiopian-calendar presentation if separately specified.

**BR-028 — History preservation.** Financial records, payment attempts, listing revisions, rental events, listing-specific contact purchases/access records, and audit records must be retained according to the retention policy and must not be casually deleted.

**BR-029 — Required listing location.** Every property listing must reference one town, one neighborhood within that town, and one active area within that neighborhood. A neighborhood without at least one active area cannot be used for new listings. The advertiser may optionally provide a landmark or additional location detail as free text. This text must not expose the exact property address publicly.

**BR-030 — Draft-first creation.** Creating a listing creates a `draft`; it does not automatically place the listing in the administrator review queue.

**BR-031 — Explicit submission.** Only the advertiser who owns an editable listing may submit it. Submission is a distinct operation and is accepted only when all required listing information is valid and the configured minimum number of photos is present.

**BR-032 — Review snapshot protection.** A listing in `pending_review` is read-only to its advertiser. Listing details and photos must not change while the administrator is reviewing that submission.

**BR-033 — Rejected listing correction.** A rejected listing remains owned by its advertiser and may be edited. The advertiser must explicitly resubmit it; resubmission repeats the required-field and minimum-photo validations and returns it to `pending_review`.

**BR-034 — No duplicate submission.** A listing in `pending_review`, `approved_unpaid`, `published`, `expired`, or `archived` cannot be submitted again through the draft-submission operation. A listing in `rejected` may be resubmitted only after the advertiser has corrected it and the submission validations pass.

---

## 6. Listing lifecycle and visibility

### 6.1 Lifecycle status

The listing lifecycle shall use the following states:

- `draft` — created and editable by its advertiser; not submitted for review and never publicly visible.
- `pending_review` — explicitly submitted and awaiting administrator review; advertiser edits are blocked.
- `rejected` — rejected by an administrator with a reason; editable by its advertiser and eligible for correction and resubmission.
- `approved_unpaid` — approved by an administrator and awaiting the required listing payment, unless the configured fee is zero.
- `published` — approved and paid (or approved with a zero fee); eligible for public visibility when all other visibility conditions are met.
- `expired` — publication validity has ended.
- `archived` — no longer active.

The normal new-listing transition sequence is `draft` → `pending_review` → (`rejected` → `pending_review` as needed) → `approved_unpaid` → `published`. If the configured listing fee is zero, an approved listing may proceed directly to `published`. Invalid or repeated transitions shall be rejected. Existing revision, moderation-hold, expiry, and reactivation rules continue to apply.

### 6.2 Availability status

Availability shall be represented separately:

- `available`
- `rented`
- `unavailable`

A listing can be published but rented. A listing can also be expired while its last known availability value remains available. These dimensions must not be collapsed into one status field.

### 6.3 Public visibility

A listing is eligible for available search only when all conditions are true:

1. Lifecycle status is `published`.
2. Availability is `available`.
3. It is not under a moderation hold.
4. The advertiser account is active.
5. `expires_at` is later than the current time.

The Recently Rented section uses separate eligibility rules and must label those entries as rented.

### 6.4 Expiry and background processing

Correctness shall not depend on a scheduled worker having already run. Public visibility and access eligibility shall be checked using timestamps at query/service time. A worker may perform side effects such as changing a lifecycle state to expired, recording events, and sending reminders.

### 6.5 Renewal

Administrators shall configure renewal eligibility windows, grace periods, extension length, and any renewal fee. A renewal shall be recorded as an event and shall update the last-confirmed date. The public listing should show when availability was last confirmed.

### 6.6 Reactivation

A rented listing may be reactivated only when allowed by the configured rules and after a new listing payment is confirmed. If the property identity has materially changed, it must be treated as a new listing rather than a free edit.

---

## 7. Dynamic configuration requirements

The application shall separate configurable business data into:

1. **Scalar settings:** listing validity, photo limits, reminder timing, payment windows, renewal windows, Recently Rented display period, and similar rules.
2. **Versioned plans/settings:** global and town-specific listing fee plans, global per-listing contact-access pricing/duration, and promotion plans.
3. **Purchase snapshots:** the exact price, currency, selected pricing scope, plan version, listing identifier (for contact access), and terms applied to each order and resulting benefit.

Administrators shall be able to manage these through the admin interface. The backend shall validate setting types and safe ranges. Price zero shall be allowed for launch promotions or pilots. Changing a plan shall create a new effective plan version rather than rewriting terms already purchased.

---

## 8. Non-functional requirements

### 8.1 Security

**NFR-001 — Password security.** Passwords shall be hashed using Argon2id or an equivalently strong approved password-hashing algorithm.

**NFR-002 — Token security.** Authentication shall use short-lived access tokens and rotating refresh tokens. Refresh tokens shall be stored hashed and support revocation and reuse detection.

**NFR-003 — Authorization.** Every owner operation shall verify ownership on the server. Administrative endpoints shall require administrator authorization and two-factor authentication.

**NFR-004 — Contact confidentiality.** Public response schemas shall be separate from contact-authorized response schemas. Tests shall verify that public endpoints never return contact fields.

**NFR-005 — Input validation.** All client input shall be validated by the backend. Clients shall not be allowed to assign protected fields such as owner ID, role, status, fee amount, payment confirmation, or expiry timestamps.

**NFR-006 — Rate limiting.** Authentication, listing creation, listing-specific contact-access purchases, reporting, and payment submission shall have appropriate rate limits or abuse controls.

**NFR-007 — Upload security.** Image uploads shall use an allow-list of formats and verify actual content, not only filename extensions. SVG shall be rejected. EXIF GPS metadata shall be stripped or otherwise prevented from exposing exact property coordinates.

**NFR-008 — Transport security.** Production traffic shall use HTTPS. Secrets shall be supplied through environment/secret configuration and never committed to source control.

**NFR-009 — Database privileges.** The runtime application database role shall not have schema-changing privileges. Migrations shall use a separate database role. Audit and immutable history records shall be protected from ordinary application updates/deletes.

**NFR-010 — Admin audit.** Sensitive administrator actions shall be recorded with actor and timestamp and appropriate before/after values.

### 8.2 Reliability and data integrity

**NFR-011 — Transactions.** Operations that change payment state and fulfill an order shall execute atomically within database transactions.

**NFR-012 — Idempotency.** Retried requests and background jobs shall not create duplicate fulfillment, unlocks, or notifications.

**NFR-013 — Concurrency.** The backend shall protect payment confirmation, contact-access fulfillment, and other limited-resource operations against race conditions using database constraints and transaction locking where needed.

**NFR-014 — Persistence.** PostgreSQL data shall be stored persistently and backed up regularly.

**NFR-015 — Recovery.** Before public launch, the project shall test restoration from a database backup.

### 8.3 Performance and scalability

**NFR-016 — Initial scale.** The system shall be designed for a local marketplace with thousands of listings and users, not global-scale traffic at launch.

**NFR-017 — Search performance.** Common listing searches shall use appropriate database indexes and bounded pagination.

**NFR-018 — Media delivery.** Listing photos should be served through a dedicated media provider/CDN rather than repeatedly proxied through the application server.

**NFR-019 — Mobile usability.** The website shall be responsive and usable on common mobile devices and slower mobile networks.

**NFR-020 — Efficient architecture.** The initial backend shall use a modular monolith and one PostgreSQL database. Additional infrastructure shall be introduced only when a measured need justifies it.

### 8.4 Usability and localization

**NFR-021 — Responsive design.** Public browsing, listing creation, and payment submission shall work on mobile, tablet, and desktop screen sizes.

**NFR-022 — Localization.** System-managed UI text shall support Afaan Oromoo, Amharic, and English.

**NFR-023 — Ethiopic typography.** The frontend shall use fonts that correctly render Ethiopic scripts, such as Noto Sans Ethiopic, with appropriate fallback behavior.

**NFR-024 — Clear pricing.** The system shall show the single-listing contact-access price, currency, access duration, and relevant conditions before a user creates an order.

**NFR-025 — Clear listing status.** Available, rented, unavailable, expired, and promoted states shall be communicated clearly to users.

### 8.5 Maintainability and deployment

**NFR-026 — Modular backend.** Backend modules shall separate identity, catalogue, listings, moderation, pricing, billing, contact access, promotions, notifications, and administration.

**NFR-027 — Layering.** API routers shall handle request/response concerns; services shall contain business rules and transaction ownership; data access shall be separated from endpoint code.

**NFR-028 — Database migrations.** Schema changes shall be managed through Alembic migrations and tested before deployment.

**NFR-029 — Automated quality checks.** Ruff and pytest shall run in the development workflow and CI.

**NFR-030 — Observability.** Production shall have structured logs, error monitoring, and uptime monitoring. Logs must not expose passwords, tokens, or protected contact details.

**NFR-031 — Backups.** Database backups shall be stored separately from the running database host and periodically restore-tested.

---

## 9. Technical architecture constraints

### 9.1 Backend

- Python
- FastAPI
- PostgreSQL
- SQLAlchemy ORM
- Alembic
- Pydantic and Pydantic Settings
- Psycopg PostgreSQL driver
- PyJWT for token handling
- pwdlib with Argon2 for password hashing
- pytest and HTTPX for tests
- Ruff for linting and code quality

### 9.2 Frontend

The planned frontend stack is:

- React
- Vite
- React Router
- TanStack Query
- react-i18next
- Tailwind CSS
- TypeScript types generated from FastAPI OpenAPI where practical

The public listing pages shall support stable URLs and share previews. A server-rendered preview route or another suitable metadata strategy shall be used so social platforms can read listing title, description, and image metadata.

### 9.3 Architecture style

The initial system shall be a modular monolith with one PostgreSQL database. It shall not be split into microservices for the MVP. Business logic shall be centralized in service functions rather than duplicated across routers.

### 9.4 Media storage

Listing images shall be stored using an external image/media provider such as Cloudinary or an equivalent service. The browser should upload directly using signed upload authorization where supported. The backend shall store media references and validate upload metadata and ownership.

### 9.5 Background tasks

A small scheduled worker or scheduled command may handle expiry side effects, reminders, and cleanup. Jobs must be idempotent. Search visibility and contact-access expiry must still be enforced by checking timestamps in normal application queries, not by relying solely on a job.

### 9.6 Infrastructure not required at launch

Redis, Celery, Elasticsearch, Kubernetes, and microservices are not required for the initial launch. PostgreSQL and a simple scheduled worker are sufficient for the expected initial scale unless real operational measurements show otherwise.

---

## 10. Acceptance criteria

The MVP shall not be considered ready for public launch until the following end-to-end criteria are met.

### 10.1 Account and advertiser journey

1. A visitor can register and sign in using the supported identity flow.
2. The same account can browse properties and advertise properties.
3. One advertiser can create multiple independent listings.
4. A user cannot edit or manage another user's listing.

### 10.2 Listing journey

5. An advertiser can create and save a draft listing with common and type-specific fields without submitting it for review.
6. The form displays only the dynamic fields configured for the selected property type.
7. An advertiser can add, replace, reorder, and delete photos while the listing is editable.
8. The advertiser cannot submit a listing until all required listing information is valid and the configured minimum number of photos is present.
9. Successful submission changes the listing status to `pending_review` and places it in the administrator review queue.
10. An advertiser cannot change listing details or photos while the listing is `pending_review`.
11. An administrator can approve or reject a submitted listing; rejection includes a reason.
12. An advertiser can correct a rejected listing and explicitly resubmit it for review.
13. A listing is not published before approval and required payment confirmation, except when its configured fee is zero.
14. After approval and required payment confirmation, the listing is published and its validity begins.
15. Ordinary edits to the same property are free and retained in revision history, subject to lifecycle and moderation rules.
16. A suspicious property-identity change is held for review while the last approved version remains public.
17. A genuinely different property requires a new listing and fee.
18. Marking a listing rented removes it from available search and places it in Recently Rented when eligible.
19. Reactivating a rented property requires a new confirmed listing payment and preserves history.
20. One listing's status changes do not affect another listing owned by the same user.
21. A listing cannot be saved/submitted without selecting a town, a neighborhood belonging to that town, and an active area belonging to that neighborhood.
22. A neighborhood with no active areas is unavailable for new listings, even if the neighborhood record exists.
23. The advertiser may leave the landmark/additional location detail blank; when provided, it is treated as approximate guidance and must not expose the exact property address publicly.

### 10.3 Search and privacy

20. A visitor can browse and filter listings without registering.
21. Search results exclude rented, unavailable, expired, unpublished, and held listings.
22. Public listing pages show public property information and approximate location without revealing the exact address.
23. Public APIs and pages never expose advertiser phone numbers.
24. A user without unexpired, confirmed contact access for the specific listing cannot retrieve its protected contact information.

### 10.4 Payments and contact access

25. A user can create an order using the active listing-fee, per-listing contact-access, or promotion pricing.
26. The order preserves the price and terms shown when it was created.
27. A submitted receipt does not automatically confirm payment.
28. An administrator can verify or reject a payment and record the verified amount or rejection reason.
29. Confirming an order fulfills it exactly once.
30. A contact-access order is associated with exactly one listing.
31. Contact access begins only after payment confirmation and lasts for the configured duration.
32. A user must make a separate purchase for each different listing.
33. A user with unexpired access can retrieve the same listing’s contact details again without paying again during that access period.
34. Contact access expires at the purchased expiry time.
35. If the listing becomes rented after purchase, access remains available until expiry and the rented status is shown.
36. A validated unavailable/wrong listing complaint is handled through the configured single-listing remedy; no reusable slots or credits are issued.

### 10.5 Administration and configuration

36. An administrator can change property types and dynamic fields without code changes.
37. An administrator can change global listing fees and configure town-specific overrides per property type without code changes.
38. A new listing uses its town-specific fee when an active override exists; otherwise, it uses the global fee for its property type.
39. Changing a fee plan does not alter an existing order or completed purchase.
40. An administrator can configure each town's primary interface language from Afaan Oromoo, Amharic, or English.
41. A user's explicit language preference takes precedence over the town's primary language; visitors without a preference receive the town default when a town context is available.
42. A configuration change does not alter an existing order or active contact-access purchase.
43. Administrative configuration, payment, moderation, and suspension actions are audited.
44. An administrator can review reports and investigate suspicious listings.
45. Admin access requires the configured two-factor authentication.

### 10.6 Quality and operations

46. Automated tests cover the critical business rules, authorization, payment fulfillment, expiry, and contact privacy.
47. Ruff and pytest pass in CI.
48. Database schema changes are applied through Alembic migrations.
49. Production traffic uses HTTPS and secrets are not committed.
50. Database backups are configured and a restore test has been completed.
51. The responsive interface supports Afaan Oromoo, Amharic, and English system text.

---

## 11. Future enhancements

The following are deliberately deferred and require separate prioritization and requirements before implementation:

- Native Android and iOS applications.
- Dedicated event-space calendar, availability management, booking, and reservation workflows.
- Automated payment-provider integrations and webhooks.
- SMS, WhatsApp, and additional notification integrations.
- Large-scale commercial rollout across additional towns before the initial market is validated; the system must nevertheless support adding towns through admin-managed location data.
- Advanced map-based search and exact-location sharing after contact access.
- Advanced image OCR and duplicate-image detection.
- Advanced analytics and advertiser reputation features.
- Additional search infrastructure if measured traffic requires it.
- Automated translation of advertiser descriptions, if ever desired.

---

## 12. Assumptions, constraints, and open operational policies

1. Shashamane is the initial market. Town, neighborhood, and area data shall be configurable so additional towns can be added without code changes. No country or region hierarchy is required for the current product scope.
2. Listing fees shall support a global default per property type and optional town-specific overrides. Per-listing contact-access pricing and duration shall be configurable globally for the MVP; each purchase applies to one listing only.
3. The initial product is a website, not a native mobile application.
4. The MVP uses manual payment verification.
5. Exact payment methods, account instructions, and administrator verification service levels must be configured before real transactions are accepted.
6. The default values stated in this SRS are seed values only. Administrators may change them.
7. The owner is responsible for marking a property rented or unavailable when its status changes.
8. KiraLink does not guarantee that an advertiser owns a property. It provides reporting and investigation tools and does not require ownership-document uploads from every advertiser in the MVP.
9. The system shall store timestamps in UTC and display them using Africa/Addis_Ababa local time.
10. Legal terms, privacy notices, data-retention rules, business licensing, and tax treatment shall be reviewed with an appropriate local professional before public launch.
11. The exact off-site expiry-reminder channel shall be selected before launch.
12. The exact presentation order for promoted listings shall be defined when promotion behavior is implemented; promotion must not override availability, expiry, moderation, or contact-privacy rules.
13. Any change to this agreed baseline shall be recorded as a versioned requirements change rather than silently altering the implementation contract.

---

## 13. Approval and change control

This SRS Version 1.3 is the current agreed requirements baseline for KiraLink implementation. Versions 1.0–1.2 remain historical baselines. New findings may justify changes, but changes must be documented with:

- Requirement identifier(s) affected.
- Reason for change.
- Expected impact on database schema, API, frontend, security, and tests.
- Whether existing orders, listings, or contact-access purchases are affected.
- New document version and approval date.

### 13.1 Version history

| Version | Date | Change |
|---|---|---|
| 1.0 | 11 December 2026 | Initial approved development baseline. |
| 1.1 | 15 December 2026 | Added the required town → neighborhood → area hierarchy; required at least one active area before a neighborhood can be used for new listings; made landmark/additional location detail optional; expanded search and acceptance criteria; clarified approximate-location privacy. |
| 1.2 | 18 December 2026 | Refined listing lifecycle to use draft-first creation and explicit submission for administrator review; made minimum-photo and required-field validation a submission requirement; protected listings from advertiser edits while pending review; defined rejection, correction, and resubmission behavior. |
| 1.3 | 21 December 2026 | Added global default and town-specific listing-fee overrides per property type, and an administrator-configurable primary interface language per town. Preserved the existing town → neighborhood → area hierarchy and global contact pricing. |
| 1.4 | 22 December 2026 | Replaced multi-slot contact packages with a single-listing contact-access purchase: one purchase grants access to one listing, another listing requires another purchase, and the access period starts at payment confirmation. |

**End of KiraLink SRS Version 1.4**

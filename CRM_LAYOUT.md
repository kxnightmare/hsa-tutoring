# Current HSA CRM: layout and features

My notes from looking through the current admin dashboard (https://tutors.tutoring.hsa.net/admin) on 2026-11-20.
These describe pages and columns only. No personal data from the CRM is copied here.

Vocabulary: the platform calls tutors "Hosts".

## Top navigation
Home | Hosts | Students | Chat | Message Logs | Sessions | Reviews | Packages | Help
Right side: Chat button, "Start Training" button, account menu (Admin settings, Return to site, Logout).

Shared patterns on almost every list page:
- Date range chips: Last 24h / 7d / 14d / 30d / All / Custom
- Search box plus per-column filter boxes
- Export as CSV
- Gear icon (column settings)
- Pagination (10 rows per page, page X of N)
- A "..." row menu with per-record actions

## Home (dashboard)
- Sessions count with breakdown (Online / In Person / Drop In) and a per-day bar chart, with "Show Growth" toggle
- Host sign-ups over time, student sign-ups over time
- Peak times (hours distribution by time of day)
- Popular subjects chart (was empty when viewed)
- Statistics: total students, total hosts, total hours used, top subjects by count, top subjects by hours
- Top hosts by sessions, top students by sessions

## Hosts (tutors)
Tabs: Approved | Requests | Inactive | Efficiency | Invites
- Buttons: Host Availabilities, Invite a Host, Export as CSV
- Columns: picture, first name, last name, display name, email, created, approved, last login, searchable
- Row menu: View, Modify, Message, Hide from search, Manage User Group, Mark as inactive, View as user, Deactivate
- Requests tab: email, request date, approved, operator, operation date (approval queue)
- Efficiency tab: sessions count, hours available, hours booked, efficiency %

## Students
Tabs: All | Invites
- Buttons: Invite a Student, Export as CSV
- Columns: picture, first name, last name, student number, email, created, last login, verified
- Row menu: View, Book Session, Message, View as user, Deactivate

## Chat
Three-pane layout: conversation list (left), message thread with composer and attachments (middle),
profile card of the other person with "View Profile" and "Active Booking" / "View all bookings" (right).

## Message Logs
Admin monitor of ALL student-to-host messages: from (with (S)/(H) role tag), to, date, message text. Filters, CSV export.

## Sessions
Status tabs: All | Upcoming | In-Progress | Completed | Missed | Cancelled
Time chips look forward (Next 24h / 7d / 14d / 30d / Custom).
- Columns: start, end, duration (min), package, host, booked (student), type (online / in-person), session type (1-on-1), location
- Row menu: Edit/View Details

## Reviews
Two directions: Student Review Host | Host Review Student
Sub-tabs: Sessions | Questions (the review questionnaire)
Columns: service, student, host, start date, duration, subject/course, type

## Packages (left sidebar)
- Packages: catalog of package types. Columns: title, type, # of tutors, status (e.g. Deprecated), date created, "Assign Hosts" button. Buttons: Sync from Shopify, Sync to Shopify, Export.
- Requests: tutors requesting to be allowed to teach a package. Columns: tutor, package, status (Pending...), submitted at.
- Purchases: each student purchase. Columns: package, Shopify order number, name, email, status, date created, purchased hours, update hours, remaining hours. Actions: Edit Purchase, Revoke. Buttons: Create Purchase, Sync from Shopify, Export.

Payments happen in Shopify. The CRM imports each order as a "Purchase", and the purchase holds that student's hours balance.

## Help menu
Admin Guide, Host Guide, Student Guide, Technical Guide, Demo Video, Contact Support.

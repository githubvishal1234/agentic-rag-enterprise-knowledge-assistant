# Pricing and terms: a template to adapt

This is a starting point, not legal or financial advice. Have a lawyer review
the terms for your country before you use them, and set prices from your own
costs and market. Everything in [square brackets] is yours to fill in.

## What it costs you to run

Work these out before setting prices:

| Cost | How to estimate it |
|---|---|
| AI model | In testing, one question used 2,000 to 15,000 tokens (about 8,700 on average for questions the documents can't answer, more for multi-file figures). Multiply by your provider's price per token and the questions you expect per user per month. The Dashboard shows real token use once a client is live. |
| Server | One server with 2 GB of memory or more serves dozens of small companies. Add backups and a domain. |
| Your time | Onboarding, loading documents, support. |

## Plans (example structure)

| Plan | For | Includes | Price |
|---|---|---|---|
| Pilot | One team, 30 days | Up to [20] people, [500] documents, setup help | [fixed fee, credited if they subscribe] |
| Team | Small companies | Up to [50] people, [2,000] documents, [N] questions per person per month | [per user per month] |
| Business | Larger companies | More people and documents, groups and access rules, priority support | [per user per month, annual] |
| Own server | Clients who need data on their own servers | Installation with Docker on their server, updates | [setup fee + annual licence] |

Set each company's plan name and limits (people, documents, questions a
month) on the Operator page; the service enforces them. It shows each
company's questions and AI tokens this month, which is what you invoice from.
Suspend a company that doesn't pay; delete its data when the contract ends.

## Terms to cover (outline)

1. **The service.** What's included; that it's provided over the internet (or
   installed on their server); planned availability, e.g. [99.5%] a month.
2. **Their data stays theirs.** The client owns their documents, questions and
   answers. You use them only to provide the service.
3. **The AI provider.** Questions and the document passages found are sent to
   [AI provider] to write answers. Name the provider and its location; say
   whether it keeps or trains on the data (check its terms).
4. **Answers can be wrong.** Answers come from an AI model and should be
   checked against the cited sources, especially figures used for tax, audit,
   payroll or legal decisions.
5. **Security.** Each company's data is stored separately; passwords are
   hashed; access can be limited to groups. Say where servers are and how
   often backups run.
6. **Their responsibilities.** Who they invite, what they upload, and setting
   who can read sensitive documents.
7. **Ending the contract.** Owners can download everything as a zip
   (*Settings*); say how soon you delete their data afterwards, e.g. within
   [30] days (*Operator* page or the owner's own *Delete the company*).
8. **Payment.** Billing period, notice, price changes.
9. **Liability.** A limit, e.g. fees paid in the last [12] months.
10. **Data protection law.** A data processing agreement where needed (for
    example GDPR in the EU, or India's Digital Personal Data Protection Act
    2023); you act as processor for the client's data.

## Questions clients will ask

- *Can other companies see our documents?* No. Each company's documents, index
  and conversations are stored separately, and tested on every route.
- *Can all our staff see the payroll?* Not if you limit it to a group; admins
  and owners can always read everything.
- *Is our data used to train AI?* Depends on the AI provider's terms; answer
  from your provider's actual policy.
- *Can it connect to SharePoint or Google Drive?* Not yet; documents are
  uploaded.
- *Does it support single sign-on?* Not yet.

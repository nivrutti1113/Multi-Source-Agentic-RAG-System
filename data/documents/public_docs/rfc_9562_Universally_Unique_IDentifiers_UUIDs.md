# IETF RFC 9562: Universally Unique IDentifiers (UUIDs)

- **Source Type**: IETF RFC Standard
- **RFC Number**: `RFC 9562`
- **URL**: https://www.rfc-editor.org/rfc/rfc9562.txt

## Specification Excerpt

﻿



Internet Engineering Task Force (IETF)                          K. Davis
Request for Comments: 9562                                 Cisco Systems
Obsoletes: 4122                                               B. Peabody
Category: Standards Track                                        Uncloud
ISSN: 2070-1721                                                 P. Leach
                                                University of Washington
                                                                May 2024


                 Universally Unique IDentifiers (UUIDs)

Abstract

   This specification defines UUIDs (Universally Unique IDentifiers) --
   also known as GUIDs (Globally Unique IDentifiers) -- and a Uniform
   Resource Name namespace for UUIDs.  A UUID is 128 bits long and is
   intended to guarantee uniqueness across space and time.  UUIDs were
   originally used in the Apollo Network Computing System (NCS), later
   in the Open Software Foundation's (OSF's) Distributed Computing
   Environment (DCE), and then in Microsoft Windows platforms.

   This specification is derived from the OSF DCE specification with the
   kind permission of the OSF (now known as "The Open Group").
   Information from earlier versions of the OSF DCE specification have
   been incorporated into this document.  This document obsoletes RFC
   4122.

Status of This Memo

   This is an Internet Standards Track document.

   This document is a product of the Internet Engineering Task Force
   (IETF).  It represents the consensus of the IETF community.  It has
   received public review and has been approved for publication by the
   Internet Engineering Steering Group (IESG).  Further information on
   Internet Standards is available in Section 2 of RFC 7841.

   Information about the current status of this document, any errata,
   and how to provide feedback on it may be obtained at
   https://www.rfc-editor.org/info/rfc9562.

Copyright Notice

   Copyright (c) 2024 IETF Trust and the persons identified as the
   document authors.  All rights reserved.

   This document is subject to BCP 78 and the IETF Trust's Legal
   Provisions Relating to IETF Documents
   (https://trustee.ietf.org/license-info) in effect on the date of
   publication of this document.  Please review these documents
   carefully, as they describe your rights and restrictions with respect
   to this document.  Code Components extracted from this document must
   include Revised BSD License text as described in Section 4.e of the
   Trust Legal Provisions and are provided without warranty as described
   in the Revised BSD License.

Table of Contents

   1.  Introduction
   2.  Motivation
     2.1.  Update Motivation
   3.  Terminology
     3.1.  Requirements Language
     3.2.  Abbreviations
   4.  UUID Format
     4.1.  Variant Field
     4.2.  Version Field
   5.  UUID Layouts
     5.1.  UUID Version 1
     5.2.  UUID Version 2
     5.3.  UUID Version 3
     5.4.  UUID Version 4
     5.5.  UUID Version 5
     5.6.  UUID Version 6
     5.7.  UUID Version 7
     5.8.  UUID Version 8
     5.9.  Nil UUID
     5.10. Max UUID
   6.  UUID Best Practices
     6.1.  Timestamp Considerations
     6.2.  Monotonicity and Counters
     6.3.  UUID Generator States
     6.4.  Distributed UUID Generation
     6.5.  Name-Based UUID Generation
     6.6.  Namespace ID Usage and Allocation
     6.7.  Collision Resistance
     6.8.  Global and Local Uniqueness
     6.9.  Unguessability
     6.10. UUIDs That Do Not Identify the Host
     6.11. Sorting
     6.12. Opacity
     6.13. DBMS and Database Considerations
   7.  IANA Considerations
     7.1.  IANA UUID Subtype Registry and Registration
     7.2.  IANA UUID Namespace ID Registry and Registration
   8.  Security Considerations
   9.  References
     9.1.  Normative References
     9.2.  Informative References
   Appendix A.  Test Vectors
     A.1.  Example of a UUIDv1 Value
     A.2.  Example of a UUIDv3 Value
     A.3.  Example of a UUIDv4 Value
     A.4.  Example of a UUIDv5 Value
     A.5.  Example of a UUIDv6 Value
     A.6.  Example of a UUIDv7 Value
   Appendix B.  Illustrative Examples
     B.1.  Example of a UUIDv8 Value (Time-Based)
     B.2.  Example of a UUIDv8 Value (Name-Based)
   Acknowledgements
   Authors' Addresses

1.  Introduction

   This specification defines a Uniform Resource Name namespace for
   Universally Unique IDentifiers (UUIDs), also known as Globally Unique
   IDentifiers (GUIDs).  A UUID is 128 bits long and requires no central
   registration process.

   The use of UUIDs is extremely pervasive in computing.  They comprise
   the core identifier infrastructure for many operating systems such as
   Microsoft Windows and applications such as the Mozilla Web browser;
   in many cases, they can become exposed in many non-standard ways.

   This specification attempts to standardize that practice as openly as
   possible and in a way that attempts to benefit the entire Internet.
   The information here is meant to be a concise guide for those wishing
   to implement services using UUIDs either in combination with URNs
   [RFC8141] or otherwise.

   There is an ITU-T Recommendation and an ISO/IEC Standard [X667] that
   are derived from [RFC4122].  Both sets of specifications have been
   aligned and are fully technically compatible.  Nothing in this
   document should be construed to override the DCE standards that
   defined UUIDs.

2.  Motivation

   One of the main reasons for using UUIDs is that no centralized
   authority is required to administer them (although two formats may
   leverage optional IEEE 802 Node IDs, others do not).  As a result,
   generation on demand can be completely automated and used for a
   variety of purposes.  The UUID generation algorithm described here
   supports very high allocation rates of 10 million per second per
   machine or more, if necessary, so that they could even be used as
   transaction IDs.

   UUIDs are of a fixed size (

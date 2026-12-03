# Category -> short definition (used in the prompt so the AI knows what each means)
CATEGORIES = {
    "Urgent": "Someone asks YOU to act or reply by a near deadline (today or tomorrow), whatever the topic. Routine automated reminders with a distant due date are not Urgent",
    "Work": "Job or project related: tasks, colleagues, internal updates",
    "Finance": "Bank and account activity: statements, debit/credit/UPI transaction alerts (even when they say to contact the bank if it was not you), investments, salary or payments received",
    "Bills": "Amounts you must pay by a due date: utility, phone, rent, subscription and credit-card bills and payment reminders",
    "Orders": "Online orders, shipping, delivery, invoices and receipts for purchases",
    "Travel": "Tickets, bookings, itineraries, hotels",
    "Meetings": "Meeting invites, reminders, calendar events, scheduling",
    "Personal": "Messages from friends or family the user knows personally",
    "Social": "Social network activity: likes, follows, mentions, comments, profile views, friend requests, group invites",
    "Newsletters": "Regular subscribed content: digests, blogs, news updates",
    "Promotions": "Sales, offers, discounts, marketing and advertising",
    "Security": "Login alerts, password resets, one-time passcodes (OTP) and verification codes even when sent by a bank, account-security notices. An ordinary transaction alert is Finance, not Security",
    "Education": "Courses, college, assignments, exams, learning platforms",
    "Jobs": "Job alerts, applications, recruiters, interview invitations",
    "Notifications": "Automated product or service updates that are not marketing",
    "Other": "Messages from strangers (wrong numbers, surveys, spam, scams) and anything that does not clearly fit the categories above",
}

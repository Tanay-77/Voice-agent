# Project Notes

## Who it is for & why
I built this for my father's stationery and print shop. Instead of writing down his daily sales, stock, print counts, udhaar and pending orders, he can simply speak in Hindi or Hinglish on his phone. The assistant repeats everything back and saves it only after he confirms.

## What broke, and what I did about it
During testing, some entries weren't showing up, customer names were being saved incorrectly, and the assistant couldn't check previous udhaar balances. I fixed the file paths, corrected the customer data, added proper save verification, and built a tool to check past udhaar records.

## What the other person said or did when they tried it
My father liked it. He found it easy to use and said it could save him time at the end of the day because he wouldn't have to write everything down manually.

## What I would build next if I had one more week
I would host the agent on LiveKit Cloud so it works without my laptop running, move the data to a cloud database, and add WhatsApp reminders.

## Tools & AI systems used
LiveKit Agents, LiveKit Cloud, Sarvam AI for speech-to-text and text-to-speech, Google Gemini, Next.js, Tailwind CSS, Vercel, Telegram Bot API, and Antigravity.

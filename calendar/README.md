Usage:

Add a single user to all TeamSnap teams. Find the ICS URL for this
user's calendar, which will allow you to export all TeamSnap events
at once. You can download file to your computer, inspect it, then use
the following to prune it down to a file which can be uploaded to the
website:
$ ./pml_filterics.py -i ~/Downloads/pml.ics -o ~/Downloads/upload.ics



To import, go to Google Calendar. On the left menu, go down to "Other
Calendars", and click "+". On the Import screen, select the file
to import ("upload.ics"), and select the Calendar to upload to ("Web
Site Visible").

Note that you can upload over and over, but deleted events won't be
deleted. We can probably change the script to uploaded deleted events
with a flag to delete them, instead of just excluding them from the
import.

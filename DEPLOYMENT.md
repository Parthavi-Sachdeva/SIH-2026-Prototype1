# Deploy a shareable demo link on Render

This guide creates an HTTPS link suitable for a presentation. HTTPS is required for browser webcam permission outside `localhost`.

## Before deploying

1. Create a GitHub repository and upload the contents of this project folder.
2. Sign in to [Render](https://render.com/) with GitHub.
3. Create a **New → Blueprint** service and select the repository. Render reads `render.yaml` and creates the web service.
4. After the build completes, open the service URL Render provides, such as `https://sentinel-exam-demo.onrender.com`.

## Set secure values

In Render → service → **Environment**, replace the generated values for:

- `EXAM_ADMIN_PASSWORD`
- `EXAM_PROCTOR_PASSWORD`
- `FLASK_SESSION_SECRET`

Do not use the demo passwords in a public deployment. Re-deploy after setting them and share the Render HTTPS URL in the presentation.

## Important demo limitations

- The free tier may sleep when idle, so open the link a few minutes before presenting.
- SQLite is suitable for a prototype only. If the hosting filesystem is ephemeral, alert logs reset on redeployment or restart. Use a persistent disk or PostgreSQL for a long-running deployment.
- Browser sensing continues to analyze frames in the visitor's browser. The deployed server receives only derived event types and confidence values, not video or landmarks.
- Do not deploy this publicly as a real proctoring service without a security, legal, bias, and accessibility review.

## Add it to PowerPoint

Select the project title or a **Live demo** button → **Insert → Link** → paste the Render HTTPS URL. Include a QR code only after you have tested webcam permission on the presentation network.

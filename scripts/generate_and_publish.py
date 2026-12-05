response = client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=SterlingDispatch,
            temperature=0.95,
        ),
    )
    return response.parsed

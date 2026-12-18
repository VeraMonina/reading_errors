USE reading_errors;

SELECT * FROM mistake;

SELECT category, COUNT(*) AS values_count
FROM feature
GROUP BY category;
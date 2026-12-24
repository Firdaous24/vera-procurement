const stars = Array.from({ length: 110 }, (_, index) => ({
  x: (index * 61.8) % 100,
  y: (index * 37.3) % 78,
  index
})).filter(({ x, y }) => x > 49 || y > 56);

/** The horizon behind every screen: drawn once, never in the way. */
export function Scenery({ stars: starry = false }: { stars?: boolean }) {
  return (
    <div className="v scenery" aria-hidden="true">
      {starry ? (
      <svg className="stars">
        {stars.map(({ x, y, index }) => (
          <circle
            key={index}
            cx={`${x}%`}
            cy={`${y}%`}
            r={0.7 + (index % 4) * 0.4}
            fill={index % 5 ? "#C9B3FF" : "#7DD3FC"}
            opacity={0.35 + (index % 4) * 0.18}
          />
        ))}
      </svg>
      ) : null}
      <div className="rings">
        <i />
        <i />
        <i />
      </div>
      <div className="world" />
    </div>
  );
}

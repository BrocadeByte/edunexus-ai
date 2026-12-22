package io.github.brocadebyte.edunexus.trade.domain.dto;

import lombok.AllArgsConstructor;
import lombok.Builder;
import lombok.Data;
import lombok.NoArgsConstructor;

import java.time.LocalDateTime;
import java.util.List;

@Data
@Builder
@NoArgsConstructor
@AllArgsConstructor
public class OrderPreviewCredential {
    private Long orderId;
    private Long userId;
    private List<Long> courseIds;
    private List<Long> recommendedCouponIds;
    private LocalDateTime createdAt;
    private LocalDateTime expiresAt;
    private String status;
    private String source;
}

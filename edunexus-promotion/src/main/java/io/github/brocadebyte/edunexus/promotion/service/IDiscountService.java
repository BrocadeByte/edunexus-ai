package io.github.brocadebyte.edunexus.promotion.service;

import io.github.brocadebyte.edunexus.api.dto.promotion.CouponDiscountDTO;
import io.github.brocadebyte.edunexus.api.dto.promotion.OrderCouponDTO;
import io.github.brocadebyte.edunexus.api.dto.promotion.OrderCourseDTO;

import java.util.List;

public interface IDiscountService {
    List<CouponDiscountDTO> findDiscountSolution(List<OrderCourseDTO> orderCourses);

    CouponDiscountDTO queryDiscountDetailByOrder(OrderCouponDTO orderCouponDTO);
}
